"""Versão desktop do servidor FreefallSkydive para WPF.
Apenas o cliente da sessão atual recebe acesso ao WebSocket.
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import json
import logging
import logging.handlers
import math
import os
import re
import sys
import threading
import time
import traceback
import uuid
from array import array
from collections import deque
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, AsyncIterator, Callable

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import hmac
import socket
import secrets
import ia_local
import plano
import provedores
import voz
from interrupcao import Direcao, Escuta
DADOS = Path(os.environ["LOCALAPPDATA"]) / "SkydiveFreefall"
PREFERENCIAS = DADOS / "preferencias.json"
LOG_DIR = DADOS / "logs"
CHAVE = secrets.token_hex(32)
APP_ID = "skydive-freefall"
APP_TITLE = "Skydive Freefall"
HOST = "127.0.0.1"
DEFAULT_PORT = int(os.environ.get("SKYDIVE_PORT", "8765"))

# --------------------------------------------------------------------------
# Ajustes de velocidade (podem ser mudados por variavel de ambiente)
# --------------------------------------------------------------------------
WAIT_CAP_MS = int(os.environ.get("SKYDIVE_WAIT_CAP_MS", "450"))  # `wait` do plano vira no maximo isso
SETTLE_S = float(os.environ.get("SKYDIVE_SETTLE_S", "0.55"))  # espera a tela reagir antes do proximo turno
FIRST_TOKEN_TIMEOUT_S = float(os.environ.get("SKYDIVE_FIRST_TOKEN_TIMEOUT_S", "16"))  # 0 desliga; cobre troca de reserva
GEMINI_ATTEMPT_TIMEOUT_S = float(os.environ.get("SKYDIVE_GEMINI_ATTEMPT_TIMEOUT_S", "8"))
MOUSE_GRACE_S = float(os.environ.get("SKYDIVE_MOUSE_GRACE_S", "0.6"))  # ignora so mouse_move logo apos iniciar/retomar
FOCUS_WAIT_S = float(os.environ.get("SKYDIVE_FOCUS_WAIT_S", "0.9"))  # quanto esperar o painel devolver o foco
VOICE_LEVEL_EVERY_S = 0.055
DEBUG = os.environ.get("SKYDIVE_DEBUG", "") == "1"

log = logging.getLogger("skydive")


def _setup_logging() -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(
        LOG_DIR / "server.log", maxBytes=1_500_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    for noisy in ("uvicorn.access", "uvicorn.error", "websockets", "httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def _runs_gravavel(preferida: Path) -> Path:
    """Devolve uma pasta de telemetria em que o usuario atual consegue escrever.
    Uma pasta com permissao quebrada (ex.: criada por outro contexto) nao pode
    impedir o servico inteiro de iniciar."""
    candidatas = [
        preferida,
        DADOS / "runs-painel",
        Path(os.environ.get("TEMP", str(DADOS))) / "SkydiveFreefall" / "runs",
    ]
    for pasta in candidatas:
        try:
            pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
            teste = pasta / f".escrita-{uuid.uuid4().hex[:8]}"
            fd = os.open(teste, os.O_CREAT | os.O_WRONLY, 0o600)
            os.close(fd)
            with suppress(Exception):
                os.remove(teste)
            if pasta != preferida:
                log.warning("pasta de telemetria %s sem escrita; usando %s", preferida, pasta)
            return pasta
        except OSError as exc:
            log.warning("pasta de telemetria %s indisponivel: %s", pasta, exc)
    return preferida


def _sync_user_env(name: str) -> None:
    """Se a variavel nao veio no ambiente (ex.: launcher aberto pelo Explorer
    antes de um login novo), le do registro do usuario."""
    if os.environ.get(name):
        return
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, _ = winreg.QueryValueEx(key, name)
            if value:
                os.environ[name] = str(value)
    except Exception:
        pass


def _enable_dpi_awareness() -> None:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_enable_dpi_awareness()
_sync_user_env("GEMINI_API_KEY")
import chave
ARQUIVO_GEMINI = DADOS / "gemini.dpapi"
if chave_local := chave.ler(ARQUIVO_GEMINI):
    os.environ["GEMINI_API_KEY"] = chave_local
del chave_local

# --------------------------------------------------------------------------
# Freefall
# --------------------------------------------------------------------------
from freefall.act.executor import Executor  # noqa: E402
from freefall.act.interrupt import UserInputMonitor  # noqa: E402
from freefall.act.windows import TYPE_GAP_S  # noqa: E402
from freefall.audio.early import early_enabled  # noqa: E402
from freefall.audio.stt import make_stt, missing_key  # noqa: E402
from freefall.audio.utterance import is_stop  # noqa: E402
from freefall.audio.voice import stt_failure_reason  # noqa: E402
from freefall.brain import BrainConfig  # noqa: E402
from freefall.capture.backends import make_backend  # noqa: E402
from captura import Captura
import precisao
import visao_ui  # noqa: E402
from freefall.capture.displays import cursor_position, pick_display  # noqa: E402
from freefall.capture.ring import FrameRing  # noqa: E402
from freefall.clock import SessionClock  # noqa: E402
from freefall.config import load_config  # noqa: E402
from freefall.decide import get_decider  # noqa: E402
from freefall.providers import get_provider  # noqa: E402
from freefall.providers._http import aclose_all  # noqa: E402
from freefall.providers.base import ProviderError  # noqa: E402
from freefall.safety import KillSwitch, SafetyGate  # noqa: E402
from freefall.tasks import TaskStore  # noqa: E402
from freefall.telemetry import Telemetry  # noqa: E402
from freefall.typed_text import scrub as scrub_typed  # noqa: E402

from starlette.applications import Starlette  # noqa: E402
from starlette.responses import FileResponse, JSONResponse  # noqa: E402
from starlette.routing import Route, WebSocketRoute  # noqa: E402
from starlette.staticfiles import StaticFiles  # noqa: E402
from starlette.websockets import WebSocket, WebSocketDisconnect  # noqa: E402

# --------------------------------------------------------------------------
# Configuracao do agente
# --------------------------------------------------------------------------
PROVIDER_SPEC = os.environ.get("SKYDIVE_PROVIDER", "gemini:gemini-3.5-flash-lite")
GEMINI_FALLBACK_SPEC = os.environ.get("SKYDIVE_GEMINI_FALLBACK", "gemini-3.1-flash-lite")
STT_SPEC = os.environ.get("SKYDIVE_STT", "gemini:gemini-3.5-flash-lite")
DECIDER_SPEC = "local"

OVERRIDES: dict[str, Any] = {
    "provider": PROVIDER_SPEC,
    "runs_dir": str(DADOS / "runs"),
    "decider": DECIDER_SPEC,
    "stt": STT_SPEC,
    "stt_language": "pt-BR",
    "stt_early": "on",
    "confirmations": False,
    "risk_check": "mutating",
    "risk_threshold": 0.6,
    "risk_timeout_s": 1.0,
    "risk_fast_path": True,
    "app_response_timeout_s": SETTLE_S,
    "fps": 24.0,
    "max_edge": 1920,
    "frames_per_turn": 1,
    "jpeg_quality": 82,
    "max_seconds": float(os.environ.get("SKYDIVE_MAX_SECONDS", "180")),
    "ring_size": 8,
    "partial_every_s": 1.0,
}

MUTATING_SHOW = {"click", "double", "move", "drag", "scroll", "press", "type", "hold", "release", "wait", "point", "open", "copy"}
VERB_PT = {
    "click": "clicar",
    "double": "clicar duas vezes",
    "move": "mover o mouse para",
    "drag": "arrastar",
    "scroll": "rolar",
    "press": "pressionar",
    "type": "digitar",
    "wait": "aguardar",
    "hold": "segurar",
    "release": "soltar",
    "point": "apontar",
    "open": "abrir",
    "copy": "copiar",
}
STATUS_IDLE = "Pronta quando você quiser"
STATUS_LISTENING = "Ouvindo… pode falar"

TITLES = {
    "done": "Concluído",
    "asked": "O agente precisa de você",
    "stopped": "Parado",
    "max_turns": "Limite de passos atingido",
    "timeout": "Tempo esgotado",
    "unverified": "Resultado não confirmado",
    "error": "Algo deu errado",
    "stuck": "Agente travou repetindo ações",
}

_typed_placeholder = re.compile(r"\[typed (\d+) chars?: (\w+)\]")


def _fmt_s(seconds: float) -> str:
    if seconds < 1:
        return f"{int(round(seconds * 1000))} ms"
    return f"{seconds:.1f} s".replace(".", ",")


def describe_command_pt(cmd: Any, wait_cap_ms: int) -> str:
    verb = getattr(cmd, "verb", "")
    args = getattr(cmd, "args", {}) or {}
    raw = (getattr(cmd, "as_written", "") or getattr(cmd, "raw", "") or verb).strip()
    if verb == "type":
        n = len(str(args.get("text", "")))
        return f"digitar {n} caractere{'s' if n != 1 else ''}"
    if verb == "wait":
        ms = min(int(args.get("ms", 0) or 0), wait_cap_ms)
        return f"aguardar {_fmt_s(ms / 1000)}"
    rest = raw[len(verb):].strip() if raw.lower().startswith(verb) else raw
    rest = _typed_placeholder.sub(lambda m: f"{m.group(1)} caractere(s)", rest)
    base = VERB_PT.get(verb, verb)
    return f"{base} {rest}".strip()


def translate_reason(reason: str | None) -> str:
    r = (reason or "").strip()
    if not r:
        return ""
    low = r.lower()
    if low in {"esc pressed twice", "esc pressed twice."}:
        return "parado com Esc (2×)"
    if low == "stopped by kill switch":
        return "interrompido"
    if "needs the freefall app client" in low:
        return "este comando não funciona direto no Windows"
    if "typing interrupted" in low:
        return "digitação interrompida"
    if low.startswith("denied:"):
        return "recusado pela segurança: " + r[7:].strip()
    return r


# --------------------------------------------------------------------------
# Janela do app (compacta durante a tarefa, como o overlay do Skydive)
# --------------------------------------------------------------------------
class WindowManager:
    # O WPF escuta compact e posiciona apenas a própria janela.
    is_compact = False
    def compact(self):
        self.is_compact = True
        return True
    def expand(self):
        self.is_compact = False
        return True


class FastExecutor(Executor):
    def __init__(self, backend, clock, killswitch=None, live=False, *, wait_cap_ms: int = WAIT_CAP_MS, on_command=None):
        super().__init__(backend, clock, killswitch, live=live)
        self.wait_cap_ms = wait_cap_ms
        self.on_command = on_command
        self.bloqueio = threading.Event()

    async def execute(self, cmd, frame):
        cid = uuid.uuid4().hex[:10]
        show = getattr(cmd, "verb", "") in MUTATING_SHOW
        t0 = time.perf_counter()
        if show and self.on_command:
            self.on_command("start", cmd, cid, None, None)
        try:
            res = await super().execute(cmd, frame)
        except BaseException:
            if show and self.on_command:
                self.on_command("done", cmd, cid, (time.perf_counter() - t0) * 1000, "interrompido")
            raise
        if show and self.on_command:
            self.on_command("done", cmd, cid, (time.perf_counter() - t0) * 1000, res.error)
        return res

    async def _post_events(self, res) -> None:
        """Igual ao Executor original, mas cada `sleep` e limitado a wait_cap_ms."""
        prev = None
        count = self.user_event_count if self.live and res.command.verb == "type" else None
        before = count() if count is not None else 0
        posted = 0
        for index, ev in enumerate(res.events, 1):
            if self.killswitch.stopped:
                res.error = "stopped by kill switch"
                break
            if ev.kind == "sleep":
                ms = ev.ms
                if ms > self.wait_cap_ms:
                    ms = self.wait_cap_ms
                if ms > 0:
                    await asyncio.sleep(ms / 1000.0)
                continue
            if self.live and prev is not None and prev.kind == "mouse_move" and ev.kind == "mouse_down":
                await asyncio.sleep(0.015)
            if self.killswitch.stopped:
                res.error = "stopped by kill switch"
                break
            if self.bloqueio.is_set():
                raise asyncio.CancelledError
            if self.live and ev.kind == "unicode":
                # O backend Windows espera cerca de 300 ms em um bloco de 20
                # caracteres. Devolva o loop ao microfone entre os caracteres.
                for letra in (ev.text or "").replace("\r\n", "\n"):
                    if self.bloqueio.is_set() or self.killswitch.stopped:
                        raise asyncio.CancelledError
                    instante = time.perf_counter()
                    self.backend.post(replace(ev, text=letra))
                    await asyncio.sleep(max(.001, TYPE_GAP_S - (time.perf_counter() - instante)))
                    if count is not None and count() != before:
                        raise asyncio.CancelledError
            else:
                self.backend.post(ev)
            posted = index
            if ev.kind == "key_down" and ev.key not in self.held.keys:
                self.held.keys.append(ev.key)
            elif ev.kind == "key_up" and ev.key in self.held.keys:
                self.held.keys.remove(ev.key)
            elif ev.kind == "mouse_down":
                self.held.button = ev.button
                self.pressed_at = (ev.x, ev.y) if ev.x is not None and ev.y is not None else self.pointer
            elif ev.kind == "mouse_up":
                self.held.button = None
                self.pressed_at = None
            if ev.x is not None and ev.y is not None:
                self.pointer = (ev.x, ev.y)
            prev = ev
        if self.live and res.error:
            del res.events[posted:]


# --------------------------------------------------------------------------
# Telemetria que tambem alimenta a UI
# --------------------------------------------------------------------------
class UiTelemetry(Telemetry):
    service: "AgentService | None" = None

    def event(self, type_: str, **fields: Any) -> None:
        try:
            super().event(type_, **fields)
        except Exception:
            log.exception("telemetry write failed")
        svc = self.service
        if svc is not None:
            try:
                svc.on_telemetry(type_, fields)
            except Exception:
                log.exception("telemetry ui hook failed")


# --------------------------------------------------------------------------
# Microfone e voz
# --------------------------------------------------------------------------
def _rms16(data: bytes) -> float:
    n = len(data) // 2
    if n <= 0:
        return 0.0
    a = array("h")
    a.frombytes(data[: n * 2])
    total = 0
    for v in a:
        total += v * v
    return math.sqrt(total / n) / 32768.0


def _level_from_rms(rms: float) -> float:
    """Converte RMS (0..1) num nivel 0..1 agradavel para a animacao: ruido de
    fundo fica baixo e a voz enche as barras."""
    return max(0.0, min(1.0, (math.sqrt(rms) - .032) * 3.4))


class MicSource:
    """Fluxo continuo do microfone (16 kHz mono PCM16, blocos de 30 ms) com
    nivel RMS para a animacao da UI. Fechar de verdade libera o dispositivo."""

    RATE = 16000
    CHUNK_MS = 30

    def __init__(self, on_level: Callable[[float], None]):
        self.on_level = on_level
        self.loop = asyncio.get_running_loop()
        self.queue: asyncio.Queue[bytes | None] = asyncio.Queue(maxsize=128)
        self.stream = None
        self.closed = False
        self._last_level = 0.0

    def _cb(self, indata, frames, t, status):  # thread do PortAudio
        if self.closed:
            return
        try:
            data = bytes(indata)
            self.loop.call_soon_threadsafe(self._push, data)
        except Exception:
            pass

    def _push(self, data: bytes) -> None:
        if self.closed:
            return
        if self.queue.full():
            with suppress(asyncio.QueueEmpty):
                self.queue.get_nowait()
        with suppress(asyncio.QueueFull):
            self.queue.put_nowait(data)
        now = time.monotonic()
        if now - self._last_level >= VOICE_LEVEL_EVERY_S:
            self._last_level = now
            rms = _rms16(data)
            try:
                self.on_level(_level_from_rms(rms))
            except Exception:
                pass

    async def open(self) -> None:
        import sounddevice as sd

        blocksize = self.RATE * self.CHUNK_MS // 1000

        def _open():
            st = sd.RawInputStream(
                samplerate=self.RATE, channels=1, dtype="int16", blocksize=blocksize, callback=self._cb,
                latency="low"
            )
            st.start()
            return st

        self.stream = await asyncio.to_thread(_open)

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        st, self.stream = self.stream, None
        if st is not None:
            with suppress(Exception):
                st.stop()
            with suppress(Exception):
                st.close()
        with suppress(asyncio.QueueFull):
            self.queue.put_nowait(None)

    async def chunks(self) -> AsyncIterator[tuple[bytes, int]]:
        try:
            while True:
                try:
                    data = await asyncio.wait_for(self.queue.get(), 5)
                except TimeoutError:
                    raise RuntimeError("O Windows parou de entregar áudio. Confira o dispositivo de entrada.") from None
                if data is None:
                    break
                yield data, self.RATE
        finally:
            self.close()


class WavFileSource:
    """Fonte de teste: um WAV 16 kHz mono (ou convertido pelo sounddevice se
    preciso) em blocos de 30 ms, para validar o fluxo de voz sem microfone."""

    RATE = 16000

    def __init__(self, path: str, on_level: Callable[[float], None] | None = None):
        self.path = path
        self.on_level = on_level
        self.closed = False
        self._pcm = b""

    async def open(self) -> None:
        import wave

        def _read():
            with wave.open(self.path, "rb") as w:
                if w.getframerate() != self.RATE or w.getnchannels() != 1 or w.getsampwidth() != 2:
                    raise RuntimeError("WAV de teste precisa ser 16 kHz, mono, 16 bits")
                return w.readframes(w.getnframes())

        self._pcm = await asyncio.to_thread(_read)

    def close(self) -> None:
        self.closed = True

    async def chunks(self) -> AsyncIterator[tuple[bytes, int]]:
        step = self.RATE * 30 // 1000 * 2  # bytes por bloco de 30 ms
        try:
            for i in range(0, len(self._pcm), step):
                if self.closed:
                    break
                chunk = self._pcm[i : i + step]
                if self.on_level is not None:
                    try:
                        self.on_level(_level_from_rms(_rms16(chunk)))
                    except Exception:
                        pass
                yield chunk, self.RATE
                await asyncio.sleep(0.004)
        finally:
            self.close()


class FirstTokenGuard:
    """Se o modelo demorar demais para comecar a responder (a API gratuita as
    vezes trava por dezenas de segundos), aborta e deixa o Freefall repetir o
    turno na hora, em vez de ficar parado esperando."""

    def __init__(self, inner: Any, timeout_s: float) -> None:
        self._inner = inner
        self._timeout_s = timeout_s

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)

    def stream(self, *args: Any, **kwargs: Any) -> AsyncIterator[str]:
        return self._guard(self._inner.stream(*args, **kwargs))

    async def _guard(self, inner: AsyncIterator[str]) -> AsyncIterator[str]:
        it = inner.__aiter__()
        first = True
        try:
            while True:
                try:
                    if first:
                        chunk = await asyncio.wait_for(it.__anext__(), timeout=self._timeout_s)
                    else:
                        chunk = await it.__anext__()
                except StopAsyncIteration:
                    return
                except asyncio.TimeoutError:
                    host = getattr(self._inner, "name", "provider")
                    raise ProviderError(
                        f"HTTP 504 from {host}: sem resposta em {self._timeout_s:g}s", status=504
                    ) from None
                first = False
                yield chunk
        finally:
            aclose = getattr(it, "aclose", None)
            if aclose is not None:
                with suppress(Exception):
                    await aclose()


@dataclass
class VoiceSession:
    kind: str
    source: Any
    task: asyncio.Task
    pipe: Any


@dataclass
class _Current:
    seq: int
    brain: Any
    executor: FastExecutor
    killswitch: KillSwitch


# --------------------------------------------------------------------------
# Hub WebSocket
# --------------------------------------------------------------------------
class Hub:
    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        self.loop: asyncio.AbstractEventLoop | None = None

    async def broadcast(self, obj: dict) -> None:
        if not self.clients:
            return
        data = json.dumps(obj, ensure_ascii=False)
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send_text(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    def emit(self, obj: dict) -> None:
        """Pode ser chamado de qualquer thread."""
        loop = self.loop
        if loop is None or loop.is_closed():
            return
        try:
            loop.call_soon_threadsafe(self._emit_now, obj)
        except RuntimeError:
            pass

    def _emit_now(self, obj: dict) -> None:
        if self.clients:
            asyncio.create_task(self.broadcast(obj))


# --------------------------------------------------------------------------
# Servico do agente
# --------------------------------------------------------------------------
class AgentService:
    def __init__(self, cfg, *, debug: bool = False):
        self.cfg = cfg
        self.debug = debug
        self.loop: asyncio.AbstractEventLoop | None = None
        self.hub = Hub()
        self.window = WindowManager()
        self.clock = SessionClock()
        self.ui_telemetry: UiTelemetry | None = None
        self.tasks: TaskStore | None = None
        self.provider = None
        self.plano = plano.Plano()
        self.modelo = self.voz = ""
        self.rapido = False
        self.painel_pronto = asyncio.Event()
        self.ocupado = False
        self.login = None
        self.decider = None
        self.capturer = None
        self.ring = None
        self.exec_backend = None
        self.monitor: UserInputMonitor | None = None

        self.run_seq = 0
        self.run_task: asyncio.Task | None = None
        self.current: _Current | None = None
        self.killswitch: KillSwitch = KillSwitch()
        self.direcao: Direcao | None = None

        self.agent = "idle"  # idle | running | done | stopped | error
        self.phase = "idle"  # idle | thinking | acting | finalizing | stopping
        self.status = STATUS_IDLE
        self.task_text: str | None = None
        self.task_source: str | None = None
        self.task_started_at: float | None = None
        self.activity: list[dict] = []
        self.history: list[dict] = []
        self.last_ttft_ms: float | None = None
        self.hearing: str | None = None
        self.mic_on = False
        self.voice: VoiceSession | None = None
        self.ia_local_disponivel = False
        self.ia_local_modelo = ia_local.modelo_padrao()
        self._local_warm_task: asyncio.Task | None = None
        self._voice_stt_warned_at = 0.0
        self._voice_lock = asyncio.Lock()
        self.idle_timers: list[asyncio.TimerHandle] = []
        self.auto_compact = True
        self.compact_active = False
        self.initialized = False
        self.init_error: str | None = None
        self._capture_lost_flag = False
        self._last_activity_item: dict[str, dict] = {}
        self.uvicorn_server = None

    def opcoes(self):
        return {
            "modelos": self.plano.modelos, "plano": self.plano.tipo,
            "audio": self.plano.audio, "aviso": self.plano.erro,
            "modelo": self.modelo, "voz": self.voz,
            "gemini": bool(os.getenv("GEMINI_API_KEY")), "local": voz.disponivel("whisper"),
            "small": voz.disponivel("small"),
            "ollama": self.ia_local_disponivel, "ollama_modelo": self.ia_local_modelo,
            "login": bool(self.login), "rapidos": self.plano.rapidos,
            "rapido": self.rapido
        }

    def _atualizar_ia_local(self) -> None:
        modelos = ia_local.listar_modelos(timeout=0.8)
        self.ia_local_modelo = ia_local.modelo_padrao()
        self.ia_local_disponivel = bool(modelos is not None and ia_local.tem_modelo(modelos, self.ia_local_modelo))

    def _agendar_aquecimento(self) -> None:
        loop = self.loop
        if loop is None or self.modelo != "ollama" or not self.ia_local_disponivel:
            return
        if self._local_warm_task is not None and not self._local_warm_task.done():
            return

        async def aquecer() -> None:
            try:
                await asyncio.to_thread(ia_local.preaquecer, self.ia_local_modelo)
            except Exception:
                log.exception("falha ao pre-aquecer a IA local")

        self._local_warm_task = loop.create_task(aquecer(), name="aquecer-ia-local")

    def configurar(self, modelo, audio, salvar=False, rapido=False):
        if not isinstance(modelo,str) or not isinstance(audio,str):
            return False
        if audio not in ("chatgpt","whisper","small","gemini"):
            return False
        if audio in voz.MODELOS and not voz.disponivel(audio):
            return False
        if audio == "chatgpt" and not self.plano.audio:
            return False
        if "gemini" in (modelo,audio) and not os.getenv("GEMINI_API_KEY"):
            return False
        rapido = rapido is True and modelo in self.plano.rapidos
        if modelo == "gemini":
            primario = (
                str(getattr(self.cfg, "provider", "")).split(":", 1)[1]
                if str(getattr(self.cfg, "provider", "")).startswith("gemini:")
                else "gemini-3.5-flash-lite"
            )
            reservas = [
                parte.strip().removeprefix("gemini:")
                for parte in GEMINI_FALLBACK_SPEC.split(",")
                if parte.strip()
            ]
            cadeia = provedores.cadeia_modelos(primario, reservas)
            provedor = provedores.provedor_gemini(self.cfg, cadeia, timeout_s=GEMINI_ATTEMPT_TIMEOUT_S)
            if FIRST_TOKEN_TIMEOUT_S > 0:
                provedor = FirstTokenGuard(provedor, FIRST_TOKEN_TIMEOUT_S)
        elif modelo == "ollama":
            if not ia_local.disponivel(self.ia_local_modelo):
                self._atualizar_ia_local()
            if not self.ia_local_disponivel:
                return False
            provedor = provedores.provedor_local(self.cfg, self.ia_local_modelo)
        elif modelo in self.plano.modelos:
            provedor = self.plano.provedor(modelo)
            provedor.rapido = rapido
        else:
            return False
        if salvar:
            temp = PREFERENCIAS.with_suffix(".novo")
            temp.write_text(json.dumps(dict(modelo=modelo,voz=audio,rapido=rapido)),encoding="utf8")
            temp.replace(PREFERENCIAS)
        self.rapido = rapido
        self.modelo, self.voz, self.provider = modelo, audio, provedor
        if modelo == "ollama":
            self._agendar_aquecimento()
        return True

    async def carregar_conta(self):
        self.ocupado = True
        try:
            await asyncio.gather(self.plano.atualizar(), asyncio.to_thread(self._atualizar_ia_local))
            prefs = {}
            with suppress(ValueError, OSError):
                obj = json.loads(PREFERENCIAS.read_text(encoding="utf8"))
                if isinstance(obj,dict):
                    prefs = obj
            # Nunca trocar um destino escolhido por outro serviço sem consentimento.
            modelo = prefs.get("modelo",next(iter(self.plano.modelos),""))
            audio = prefs.get("voz", "small" if voz.disponivel("small") else "whisper")
            self.provider = None
            self.modelo = self.voz = ""
            self.configurar(modelo,audio,rapido=prefs.get("rapido",False))
        finally:
            self.ocupado = False

    async def entrar(self):
        try:
            await plano.entrar()
            await self.carregar_conta()
        except Exception:
            self.notice("Login não concluído. Tente entrar novamente pelo Codex.", "warn")
        finally:
            self.login = None
            self.emit(self.snapshot())

    # ---------------- ciclo de vida ----------------
    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.hub.loop = self.loop
        try:
            cfg = self.cfg
            # Garante o Ollama com o diretorio de modelos valido antes de ler as
            # preferencias: assim a opcao de IA local aparece e pode ser escolhida.
            try:
                await asyncio.to_thread(ia_local.garantir_servidor)
            except Exception:
                log.exception("falha ao preparar a IA local")
            await asyncio.gather(self.carregar_conta(),visao_ui.preparar())
            self.decider = get_decider(DECIDER_SPEC, cfg)

            display = pick_display(cfg.display)
            backend = make_backend("mss", cfg.exclude_bundle_ids)
            self.ring = FrameRing(cfg.ring_size)

            def _capture_lost() -> None:
                if self.loop is not None:
                    self.loop.call_soon_threadsafe(self._on_capture_lost)

            self.capturer = Captura(
                backend,
                display,
                self.clock,
                self.ring,
                fps=cfg.fps,
                max_edge=cfg.max_edge,
                jpeg_quality=cfg.jpeg_quality,
                on_capture_lost=_capture_lost,
            )
            self.capturer.start()
            log.info(
                "fallback: %s display %s %sx%s, max_edge=%s fps=%s",
                backend.name, display.display_id, display.width_pt, display.height_pt, cfg.max_edge, cfg.fps,
            )

            self.exec_backend = precisao.Mouse()
            pasta_runs = _runs_gravavel(Path(cfg.runs_dir))
            try:
                self.ui_telemetry = UiTelemetry(pasta_runs, self.clock)
            except OSError as exc:
                # Sem telemetria o agente continua funcionando; so perde o historico local.
                log.warning("telemetria local desativada: %s", exc)
                self.ui_telemetry = UiTelemetry(pasta_runs, self.clock, enabled=False)
            self.ui_telemetry.service = self
            # O registro de cada ação ocorre no loop do áudio. Evite disputar
            # o banco com outros clientes Freefall e sincronizar a cada tecla.
            # O histórico visível permanece no perfil local do WebView.
            self.tasks = TaskStore(DADOS / "tarefas.sqlite", session=self.ui_telemetry.session_id)
            if self.tasks.db.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal":
                self.tasks.db.execute("PRAGMA synchronous=NORMAL")

            # O monitor ignora a marca dos eventos enviados pelo próprio Freefall.
            # Mouse ou teclado físico pausam até o usuário corrigir ou continuar.
            if os.environ.get("SKYDIVE_NO_HOOK", "") != "1":
                try:
                    self.monitor = UserInputMonitor(
                        self.killswitch,
                        on_user_input=self._entrada_real,
                        on_kill=lambda: self._threadsafe(self._on_kill_pressed),
                    ).start()
                    if self.monitor.error:
                        log.warning("input monitor: %s", self.monitor.error)
                    else:
                        log.info("Esc x2 kill switch ativo")
                except Exception:
                    log.exception("falha ao iniciar o monitor de teclado")
                    self.monitor = None

            self.initialized = True
            log.info("servico pronto: provider=%s decider=%s wait_cap=%sms settle=%ss", getattr(self.provider,"name","offline"), DECIDER_SPEC, WAIT_CAP_MS, SETTLE_S)
        except Exception as exc:
            self.init_error = f"{type(exc).__name__}: {exc}"
            log.exception("falha ao iniciar o servico")
        self.emit({"type": "hello", "snapshot": self.snapshot()})

    async def stop(self) -> None:
        with suppress(Exception):
            await self.voice_off(announce=False)
        if self.run_task is not None and not self.run_task.done():
            with suppress(Exception):
                await self.request_stop("encerrando o aplicativo")
                await asyncio.wait_for(asyncio.shield(self.run_task), timeout=3.0)
        with suppress(Exception):
            self.window.expand()
        if self.capturer is not None:
            with suppress(Exception):
                self.capturer.stop()
        if self.monitor is not None:
            with suppress(Exception):
                self.monitor.stop()
        if self.tasks is not None:
            with suppress(Exception):
                self.tasks.close()
        if self.ui_telemetry is not None:
            with suppress(Exception):
                self.ui_telemetry.close()
        with suppress(Exception):
            await aclose_all()
        if self.login:
            self.login.cancel()
            await asyncio.gather(self.login,return_exceptions=True)
        if self._local_warm_task is not None and not self._local_warm_task.done():
            self._local_warm_task.cancel()
            await asyncio.gather(self._local_warm_task, return_exceptions=True)
        await visao_ui.fechar()
        await plano.cli.close_all()
        log.info("servico encerrado")

    def _threadsafe(self, fn: Callable[..., Any], *args: Any) -> None:
        loop = self.loop
        if loop is None or loop.is_closed():
            return
        with suppress(RuntimeError):
            loop.call_soon_threadsafe(fn, *args)

    # ---------------- utilidades ----------------
    def emit(self, obj: dict) -> None:
        self.hub.emit(obj)

    def is_busy(self) -> bool:
        return self.run_task is not None and not self.run_task.done()

    def notice(self, text: str, kind: str = "info") -> None:
        self.emit({"type": "notice", "text": text, "kind": kind})

    def _idle_status(self) -> str:
        return STATUS_LISTENING if self.mic_on else STATUS_IDLE

    def _emit_status(self) -> None:
        self.emit({"type": "status", "agent": self.agent, "phase": self.phase, "status": self.status})

    def _set_running_phase(self, phase: str, status: str) -> None:
        if self.phase == "stopping":
            return
        if (self.direcao and not self.direcao.seguir.is_set()
                and phase not in {"paused", "listening"}):
            return
        if self.agent == "running" and self.phase == phase and self.status == status:
            return
        if self.agent != "running":
            return
        self.phase = phase
        self.status = status
        self._emit_status()

    def snapshot(self) -> dict:
        info = {
            "provider": getattr(self.provider,"name",""),
            "opcoes": self.opcoes(),
            "stt": self.voz,
            "lang": "pt-BR",
            "wait_cap_ms": WAIT_CAP_MS,
            "settle_s": SETTLE_S,
            "debug": self.debug,
            "initialized": self.initialized,
            "init_error": self.init_error,
            "session": self.ui_telemetry.session_id if self.ui_telemetry else None,
            "app_dir": str(APP_DIR),
        }
        return {
            "type": "hello",
            "snapshot": {
                "seq": self.run_seq,
                "agent": self.agent,
                "phase": self.phase,
                "status": self.status,
                "task": self.task_text,
                "source": self.task_source,
                "started_at": self.task_started_at,
                "activity": self.activity,
                "history": self.history,
                "hearing": self.hearing,
                "mic": self.mic_on,
                "auto_compact": self.auto_compact,
                "compact": self.compact_active,
                "info": info,
            },
        }

    # ---------------- atividade ----------------
    def _add_activity(self, item: dict) -> dict:
        self.activity.append(item)
        if len(self.activity) > 160:
            del self.activity[: len(self.activity) - 160]
        self.emit({"type": "activity_add", "item": item})
        return item

    def _warn(self, text: str, kind: str = "warn") -> None:
        if not self.is_busy():
            return
        self._add_activity({"id": uuid.uuid4().hex[:10], "kind": kind, "text": text, "state": "done", "t": time.time()})

    # ---------------- tarefas ----------------
    async def start_task(self, text: str, source: str = "text") -> bool:
        text = re.sub(r"\s+", " ", (text or "")).strip()
        if not text:
            return False
        if not self.initialized:
            self.notice(f"O agente ainda não está pronto: {self.init_error or 'iniciando…'}", "error")
            return False
        if self.is_busy():
            return await self.retomar(text, source)
        if not self.provider or self.ocupado or self.login:
            self.notice("Abra Conta e voz para escolher o modelo e o microfone.", "warn")
            return False
        if self.compact_active and not self.window.is_compact:
            self.compact_active = False

        self._cancel_idle_timers()
        self.run_seq += 1
        seq = self.run_seq
        killswitch = KillSwitch()
        self.killswitch = killswitch
        if self.monitor is not None:
            self.monitor.killswitch = killswitch
        self.direcao = Direcao(seq)
        self.direcao.graca_ate = time.monotonic() + MOUSE_GRACE_S
        self._capture_lost_flag = False

        self.activity.clear()
        self.last_ttft_ms = None
        self.task_text = text
        self.task_source = source
        self.task_started_at = time.time()
        self.painel_pronto.clear()
        self.agent = "running"
        self.phase = "thinking"
        self.status = "Pensando…"
        self.emit({"type": "task_start", "seq": seq, "task": text, "source": source, "started_at": self.task_started_at, "activity": []})
        self._emit_status()
        self._add_activity({"id": uuid.uuid4().hex[:10], "kind": "think", "text": "Analisando a tela…", "state": "running", "t": time.time()})

        if self.auto_compact and not self.window.is_compact:
            compacted = self._safe_compact()
            if compacted:
                self.compact_active = True
                self.emit({"type": "compact", "on": True})

        self.run_task = asyncio.create_task(self._run_task(seq, text, source, killswitch), name=f"task-{seq}")
        return True

    def _safe_compact(self) -> bool:
        try:
            return self.window.compact()
        except Exception:
            log.exception("compact failed")
            return False

    def _safe_expand(self) -> bool:
        try:
            return self.window.expand()
        except Exception:
            log.exception("expand failed")
            return False

    def submit_text(self, text: str) -> None:
        asyncio.create_task(self.start_task(text, "text"))

    def pausar(self, d: Direcao | None, fala=False):
        """Bloqueia a entrada, cancela a geração e mantém a tarefa original."""
        if not d or d is not self.direcao or self.killswitch.stopped:
            return
        d.bloqueio.set()
        if d.seguir.is_set():
            d.seguir.clear()
            if d.preparo and not d.preparo.done() and not d.preparo.cancelling():
                d.preparo.cancel()
            if d.plano and not d.plano.done() and not d.plano.cancelling():
                self.current.brain.interrupt("user input")
                d.plano.cancel()
            if self.current:
                self.current.executor.release_all()
            self.capturer.pausar()
        if fala:
            self._set_running_phase("listening", "Ouvindo sua correção…")
        elif self.phase != "listening":
            self._set_running_phase("paused", "Em pausa. Fale, digite ou continue.")

    @staticmethod
    def eh_parada(texto):
        frase = precisao.normalizar(texto).strip(".!? ")
        return is_stop(texto) or frase in {
            "pare agora", "para agora", "parar tudo", "pare tudo", "cancelar",
            "cancele", "cancele a tarefa", "cancela a tarefa", "parar a tarefa"
        }

    async def retomar(self, texto="", origem="text"):
        d = self.direcao
        if not d or self.killswitch.stopped:
            return False
        if texto and self.eh_parada(texto):
            return await self.request_stop("Parado por você")
        if not texto and (d.seguir.is_set() or self.phase == "listening"):
            return False
        if origem == "text" and self.voice:
            self.voice.pipe.descartar()
        if texto:
            self.pausar(d)
            d.correcoes.append(texto)
            self._add_activity({"id": uuid.uuid4().hex[:10], "kind": "correction",
                                "text": texto, "source": origem, "state": "done", "t": time.time()})
        # Cada nova observação espera o WPF devolver o foco. O teclado nunca
        # deve escrever a correção dentro da caixa de comandos do agente.
        self.painel_pronto.clear()
        self.emit({"type": "retomar", "seq": d.seq})
        d.seguir.set()
        d.graca_ate = time.monotonic() + MOUSE_GRACE_S
        self._set_running_phase("thinking", "Revendo a tela…")
        return True

    async def _confirmar_foco(self):
        if precisao.PAINEL:
            try:
                async with asyncio.timeout(1.5):
                    await self.painel_pronto.wait()
            except TimeoutError:
                # O WPF pode estar ocupado; em vez de falhar de imediato,
                # conferimos o primeiro plano abaixo por um curto periodo.
                log.warning("foco: o painel não confirmou em 1,5 s; conferindo primeiro plano")
            # O WPF tenta devolver o foco com novas tentativas. Aqui também
            # esperamos um pouco em vez de checar uma única vez depois de 35 ms.
            prazo = time.monotonic() + FOCUS_WAIT_S
            while precisao.user.GetForegroundWindow() == precisao.PAINEL:
                if time.monotonic() >= prazo:
                    log.info("foco: painel ainda em primeiro plano depois de %.2f s", FOCUS_WAIT_S)
                    return False
                await asyncio.sleep(.025)
            if self.monitor:
                # Antes de uma retomada por voz, aguarde soltar Shift, Ctrl,
                # Alt e Windows. Só verificamos esses modificadores, sem log.
                teclas = (0x10, 0x11, 0x12, 0x5B, 0x5C)
                tentativas = 0
                while any(precisao.user.GetAsyncKeyState(vk) & 0x8000 for vk in teclas):
                    tentativas += 1
                    if tentativas == 15:
                        self.notice("Solte as teclas de atalho para continuar.")
                    await asyncio.sleep(.03)
        await self.capturer.atualizar(limite=1.2)
        if precisao.PAINEL and precisao.user.GetForegroundWindow() == precisao.PAINEL:
            log.info("foco: painel voltou a ficar em primeiro plano durante a captura")
            return False
        return True

    async def _aguardar_foco(self, d):
        while True:
            await d.seguir.wait()
            d.bloqueio.clear()
            # Uma correção pode chegar antes da primeira imagem ou até da
            # confirmação do WPF. Cancele também essa espera e descarte a imagem.
            d.preparo = asyncio.create_task(self._confirmar_foco())
            try:
                pronto = await d.preparo
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling() or not d.bloqueio.is_set():
                    raise
                continue
            finally:
                d.preparo = None
            if d.bloqueio.is_set():
                self.capturer.pausar()
                await asyncio.sleep(0)
            elif not pronto:
                log.info("pausa: foco não devolvido pela janela de destino (fase=%s)", self.phase)
                self.pausar(d)
                self.notice("Selecione a janela de destino e clique em Continuar.", "warn")
            else:
                d.graca_ate = max(d.graca_ate, time.monotonic() + MOUSE_GRACE_S)
                return

    async def _run_task(self, seq: int, text: str, source: str, killswitch: KillSwitch) -> None:
        t_start = time.monotonic()
        executor: FastExecutor | None = None
        status, summary, error = "error", "", None
        turns = commands = 0
        request = None
        d = self.direcao
        d.iniciada = True
        try:
            if killswitch.stopped:
                raise asyncio.CancelledError
            request = self.tasks.add(text, activate=True)
            executor = FastExecutor(
                self.exec_backend,
                self.clock,
                killswitch,
                live=True,
                wait_cap_ms=WAIT_CAP_MS,
                on_command=lambda phase, cmd, cid, ms, err: self._on_command(seq, phase, cmd, cid, ms, err),
            )
            executor.bloqueio = d.bloqueio
            gate = SafetyGate(
                self.decider,
                threshold=self.cfg.risk_threshold,
                timeout_s=self.cfg.risk_timeout_s,
                mode=self.cfg.risk_check,
                confirm=self._confirm_never,
                live=True,
                confirmations=False,
                fast_path=self.cfg.risk_fast_path,
            )
            max_turns = self.cfg.max_turns if self.cfg.max_turns > 0 else self.cfg.turns_for("drive")
            brain_cfg = BrainConfig(
                max_turns=max_turns,
                max_seconds=float(self.cfg.max_seconds),
                max_tokens=self.cfg.max_tokens,
                frames_per_turn=1,
                draw=False,
                platform="windows",
                app_response_timeout_s=self.cfg.app_response_timeout_s,
                dry_run=False,
                verify_done=False,
                early_done_threshold=None,
                replan_check=False,
                show_events=True,
                coordinate_space=self.cfg.coordinate_space,
                language="pt-BR",
            )
            anterior = None
            while not killswitch.stopped:
                restante = self.cfg.max_seconds - (time.monotonic() - t_start)
                if restante <= 0 or turns >= max_turns:
                    status = "timeout" if restante <= 0 else "max_turns"
                    break
                try:
                    async with asyncio.timeout(restante):
                        await self._aguardar_foco(d)
                except TimeoutError:
                    status = "timeout"
                    break
                if killswitch.stopped:
                    raise asyncio.CancelledError
                # O mesmo gate conserva o registro de texto e o mesmo ID reúne
                # notas e histórico. Só o plano, a imagem e a fila são novos.
                gate.held.clear()
                brain = precisao.Cerebro(
                    captura=self.capturer, avisar=self.emit, provider=self.provider,
                    decider=self.decider, ring=self.ring, executor=executor, gate=gate,
                    clock=self.clock, telemetry=self.ui_telemetry, tasks=self.tasks,
                    killswitch=killswitch, printer=self._printer, cursor=cursor_position,
                    ax_chain=None, front_app=None,
                    config=replace(brain_cfg, max_turns=max_turns-turns,
                                   max_seconds=self.cfg.max_seconds - (time.monotonic() - t_start)),
                )
                brain.note_task_id = request.id
                if anterior:
                    # Freefall protege inclusive contra reenvio em outro plano.
                    brain.carry_sends(anterior)
                    brain.confirmed.extend(anterior.confirmed)
                    brain._typed = anterior._typed
                    brain._typed_since_click = anterior._typed_since_click
                    brain._secure_focus = anterior._secure_focus
                for frase in d.correcoes:
                    brain.add_utterance(frase)
                pedido = d.pedido(text)
                if anterior or d.correcoes:
                    pedido += ("\nRetome a partir da tela atual. O plano anterior foi interrompido. "
                               "A digitação pode estar parcial. Confira o que já foi feito, "
                               "edite o rascunho se preciso e não repita ações nem reenvie mensagens. "
                               "A correção não confirma ações sensíveis. Em caso de dúvida, pergunte.")
                self.current = _Current(seq=seq, brain=brain, executor=executor, killswitch=killswitch)
                log.info("task %s [%s] revisão %s", seq, source, len(d.correcoes))
                d.plano = asyncio.create_task(brain.run(pedido), name=f"plano-{seq}")
                try:
                    result = await d.plano
                except asyncio.CancelledError:
                    if (asyncio.current_task().cancelling() or killswitch.stopped
                            or not d.bloqueio.is_set()):
                        raise
                finally:
                    d.plano = None
                if d.bloqueio.is_set():
                    if killswitch.stopped:
                        raise asyncio.CancelledError
                    turns += brain._turn_no
                    commands += len(brain.timings)
                    anterior = brain
                    # Aguarda a limpeza anterior antes de liberar um novo plano.
                    self.capturer.pausar()
                    await asyncio.sleep(0)
                    continue
                status = result.status
                summary = result.summary or ""
                error = result.error
                turns += int(result.turns or 0)
                commands += int(result.commands or 0)
                break
            else:
                raise asyncio.CancelledError
        except asyncio.CancelledError:
            status = "stopped"
            summary = killswitch.reason or "Parado"
            error = None
            log.info("task %s cancelada (%s)", seq, summary)
        except Exception as exc:
            status = "error"
            summary = ""
            error = f"{type(exc).__name__}: {exc}"
            log.error("task %s falhou:\n%s", seq, traceback.format_exc())
        finally:
            if executor is not None:
                with suppress(Exception):
                    executor.release_all()
            self.current = None
            self.direcao = None
            if self.voice and self.phase == "listening":
                self.voice.pipe.descartar()
            self.capturer.pausar()

        # ---- finaliza ----
        if request is not None and status == "done":
            with suppress(Exception):
                rec = self.tasks.get(request.id)
                if rec is not None and rec.status != "done":
                    self.tasks.done(request.id)

        elapsed = max(0.0, time.monotonic() - t_start)
        if status == "stopped":
            summary = translate_reason(summary) or "Parado"
        elif status == "error" and error:
            error = translate_reason(error)
        title = TITLES.get(status, status)
        ok = status == "done"
        result_payload = {
            "status": status,
            "ok": ok,
            "title": title,
            "summary": (summary or "").strip(),
            "error": (error or "").strip() or None,
            "elapsed_ms": round(elapsed * 1000),
            "turns": turns,
            "commands": commands,
            "ttft_ms": round(self.last_ttft_ms) if self.last_ttft_ms else None,
            "task": d.pedido(text),
            "source": source,
            "at": time.time(),
            "seq": seq,
        }
        if seq != self.run_seq:
            return

        # fecha o item "Analisando a tela..."
        for item in self.activity:
            if item.get("state") == "running" and item.get("kind") == "think":
                item["state"] = "done"
                self.emit({"type": "activity_update", "id": item["id"], "state": "done", "stale": True})

        # restaura a janela
        if self.compact_active:
            self._safe_expand()
            self.compact_active = False
            self.emit({"type": "compact", "on": False})

        # historico
        hist = {k: result_payload[k] for k in ("status", "ok", "title", "summary", "error", "elapsed_ms", "turns", "commands", "ttft_ms", "task", "source", "at")}
        self.history.insert(0, hist)
        del self.history[40:]

        if status == "done":
            self.agent, self.phase, self.status = "done", "done", "Concluído"
        elif status == "stopped":
            self.agent, self.phase, self.status = "stopped", "stopped", "Parado"
        else:
            self.agent, self.phase, self.status = "error", "error", title

        self.emit({"type": "result", "result": result_payload, "history_item": hist})
        self._emit_status()
        self._schedule_idle(seq)
        log.info(
            "task %s terminou: %s em %.0f ms (%s turnos, %s comandos, ttft=%s)",
            seq, status, elapsed * 1000, turns, commands, result_payload["ttft_ms"],
        )

    async def _confirm_never(self, cmd, verdict) -> bool:
        # confirmations=False ja libera quase tudo; o que sobrar (senhas, pagar,
        # assinar, fechar) e negado na hora, sem travar a UI.
        self._warn("Ação sensível precisa de confirmação e foi recusada: " + describe_command_pt(cmd, WAIT_CAP_MS))
        return False

    async def request_stop(self, reason: str = "Parado por você") -> bool:
        if not self.is_busy() and self.current is None:
            return False
        if self.voice:
            self.voice.pipe.descartar()
        ks = self.killswitch
        if not ks.stopped:
            ks.trigger(reason)
        if self.agent == "running":
            self.phase = "stopping"
            self.status = "Parando…"
            self._emit_status()
        if self.current is not None:
            with suppress(Exception):
                self.current.executor.release_all()
        # Um cancelamento antes da primeira instrução de uma coroutine impediria
        # a emissão do resultado. Nesse caso o próprio início já vê o kill switch.
        if (self.direcao and self.direcao.iniciada and self.run_task
                and not self.run_task.done() and not self.run_task.cancelling()):
            self.run_task.cancel()
        return True

    def _pausar_por_entrada(self, d, kind: str) -> None:
        if d is not self.direcao or self.killswitch.stopped:
            return
        atual = self.current
        turno = getattr(getattr(atual, "brain", None), "_turn_no", 0) if atual is not None else 0
        log.info("pausa por entrada real: %s (fase=%s, turno=%s)", kind, self.phase, turno)
        self.pausar(d)

    def _entrada_real(self, kind, code, at):
        # O hook não toca em objetos asyncio. O bloqueio síncrono também
        # protege a janela entre a chegada do movimento e a entrega do aviso.
        d = self.direcao
        if not d or d.bloqueio.is_set() or self.killswitch.stopped:
            return
        if kind == "mouse_move":
            # Depois de enviar/retomar, o tremor de quem solta o Enter ou clica
            # em Continuar não pode interromper a tarefa antes do primeiro turno.
            # Cliques, roda do mouse e teclas continuam pausando na hora.
            if time.monotonic() < d.graca_ate:
                return
        # Vale desde o primeiro modificador real (Ctrl ou Alt). Ignorar só
        # parte do atalho deixaria uma tecla do agente virar uma combinação.
        if kind in {"mouse_down", "scroll", "mouse_move", "key_down"}:
            d.bloqueio.set()
            self._threadsafe(self._pausar_por_entrada, d, kind)

    def _on_kill_pressed(self) -> None:
        if self.is_busy():
            asyncio.create_task(self.request_stop("Esc pressionado duas vezes"))
        elif self.mic_on:
            asyncio.create_task(self.voice_off())
        else:
            log.info("Esc x2 pressionado sem tarefa ativa")

    def _on_capture_lost(self) -> None:
        if self._capture_lost_flag:
            return
        self._capture_lost_flag = True
        log.error("captura de tela perdida: %s", getattr(self.capturer, "last_error", None))
        if self.is_busy():
            self.notice("A captura de tela falhou; tarefa interrompida.", "error")
            if self.current is not None:
                with suppress(Exception):
                    self.current.executor.release_all()
            asyncio.create_task(self.request_stop("captura de tela falhou"))

    # ---------------- retorno de comandos / telemetria ----------------
    def _on_command(self, seq: int, phase: str, cmd: Any, cid: str, ms: float | None, err: str | None) -> None:
        if seq != self.run_seq:
            return
        verb = getattr(cmd, "verb", "")
        if phase == "start":
            if verb != "wait":
                self._set_running_phase("acting", "Executando…")
            label = describe_command_pt(cmd, WAIT_CAP_MS)
            item = {
                "id": cid,
                "kind": "action",
                "verb": verb,
                "text": label,
                "raw": scrub_typed(getattr(cmd, "as_written", "") or label),
                "state": "running",
                "t": time.time(),
            }
            self._last_activity_item[cid] = item
            if len(self._last_activity_item) > 300:
                for key in list(self._last_activity_item)[:100]:
                    self._last_activity_item.pop(key, None)
            self._add_activity(item)
        else:
            item = self._last_activity_item.get(cid)
            if item is None:
                return
            if err:
                item["state"] = "error"
                item["error"] = translate_reason(err)
                self.emit({"type": "activity_update", "id": cid, "state": "error", "ms": round(ms or 0), "error": item["error"]})
            else:
                item["state"] = "done"
                item["ms"] = round(ms or 0)
                self.emit({"type": "activity_update", "id": cid, "state": "done", "ms": item["ms"]})

    def on_telemetry(self, type_: str, fields: dict) -> None:
        if not self.is_busy():
            return
        if type_ == "turn":
            self.last_ttft_ms = None
            self._set_running_phase("thinking", "Pensando…")
            # fecha itens "think" antigos e abre um novo
            for it in self.activity:
                if it.get("kind") == "think" and it.get("state") == "running":
                    it["state"] = "done"
                    self.emit({"type": "activity_update", "id": it["id"], "state": "done", "stale": True})
            self._add_activity({"id": uuid.uuid4().hex[:10], "kind": "think", "text": "Analisando a tela…", "state": "running", "t": time.time()})
        elif type_ == "turn_done":
            if self.current and getattr(self.current.brain,"direto",""):
                return
            ttft = fields.get("ttft_ms")
            if isinstance(ttft, (int, float)):
                self.last_ttft_ms = float(ttft)
            if not fields.get("commands"):
                self._set_running_phase("finalizing", "Finalizando…")
            self.emit({"type": "metric", "ttft_ms": round(ttft) if isinstance(ttft, (int, float)) else None})
        elif type_ == "done_check" and fields.get("ok") is False:
            reason = str(fields.get("reason") or "")
            if "changed nothing" in reason or "no visible change" in reason:
                self._warn("Não detectei mudança na tela após a ação.")
        elif type_ == "provider_error":
            self._warn("Erro do modelo: " + str(fields.get("error") or "")[:200], "error")
        elif type_ == "rejected":
            self._warn("O modelo escreveu um comando inválido e ele foi ignorado.")
        elif type_ == "stream_diverged":
            self._warn("A resposta do modelo veio fora de ordem; turno interrompido.")

    def _printer(self, msg: str) -> None:
        try:
            text = scrub_typed(str(msg)).rstrip()
        except Exception:
            text = str(msg).rstrip()
        if not text:
            return
        try:
            with open(LOG_DIR / "brain.log", "a", encoding="utf-8") as fh:
                fh.write(f"[{time.strftime('%H:%M:%S')}] {text}\n")
        except Exception:
            pass
        low = text.strip()
        if not self.is_busy():
            return
        if "REFUSED" in low and not low.startswith("REJECTED"):
            self._warn("Comando recusado: " + low[:170])
        elif low.startswith("provider error"):
            self._warn("Erro do modelo: " + low[:200], "error")

    # ---------------- idle ----------------
    def _cancel_idle_timers(self) -> None:
        for h in self.idle_timers:
            with suppress(Exception):
                h.cancel()
        self.idle_timers.clear()

    def _schedule_idle(self, seq: int, delay: float = 8.0) -> None:
        loop = self.loop
        if loop is None:
            return

        def _back():
            if seq == self.run_seq and not self.is_busy() and self.agent in ("done", "stopped", "error"):
                self.agent = "idle"
                self.phase = "idle"
                self.status = self._idle_status()
                self._emit_status()

        with suppress(Exception):
            self.idle_timers.append(loop.call_later(delay, _back))

    # ---------------- voz ----------------
    def _on_level(self, v: float) -> None:
        if self.mic_on:
            self.emit({"type": "level", "v": round(float(v), 3)})

    def _voice_stt_error(self, exc: BaseException) -> None:
        now = time.monotonic()
        if now - self._voice_stt_warned_at < 4.0:
            return
        self._voice_stt_warned_at = now
        reason = stt_failure_reason(exc)
        ajuda = " Desligue o microfone e escolha Whisper em Conta e voz." if self.voz == "chatgpt" else ""
        self.emit({"type": "notice", "text": f"Não consegui transcrever o áudio ({reason}).{ajuda}", "kind": "warn"})

    def _set_hearing(self, text: str | None) -> None:
        text = (text or "").strip() or None
        if text == self.hearing:
            return
        self.hearing = text
        self.emit({"type": "hearing", "text": text})

    def iniciar_fala(self):
        d = self.direcao
        self._set_hearing(None)
        if d:
            self.pausar(d, fala=True)
        return d

    async def concluir_fala(self, alvo, texto):
        if not self.mic_on or alvo is not self.direcao:
            return
        if not texto:
            if alvo is None:
                self.notice("Não entendi a fala. Repita mais perto do microfone.", "warn")
            self._fala_incompleta()
            return
        self._set_hearing(texto[:240])
        try:
            if self.eh_parada(texto):
                await self.request_stop("Interrompido por voz")
            elif alvo and precisao.normalizar(texto).strip(".!? ") in {
                    "nao", "espera", "espere", "aguarde", "pausa", "pausar", "pause", "um momento"}:
                self._set_running_phase("paused", "Em pausa. Fale, digite ou continue.")
            elif alvo:
                await self.retomar(texto, "voice")
            else:
                await self.start_task(texto, "voice")
        finally:
            self._set_hearing(None)

    def _fala_incompleta(self):
        if self.phase == "listening":
            self._set_running_phase("paused", "Em pausa. Repita, digite ou continue.")
            self.notice("Não recebi uma correção clara. A tarefa continua em pausa.", "warn")

    async def voice_on(self) -> bool:
        async with self._voice_lock:
            if self.mic_on and self.voice is not None:
                return True
            if not self.initialized:
                self.notice(f"O agente ainda não está pronto: {self.init_error or 'iniciando…'}", "error")
                return False
            err = await self._open_voice("mic")
            if err:
                self.notice(err, "error")
                self.mic_on = False
                self.emit({"type": "mic", "on": False, "error": err})
                if self.agent == "idle":
                    self.status = self._idle_status()
                    self._emit_status()
                return False
            self.mic_on = True
            self.emit({"type": "mic", "on": True})
            if self.agent == "idle":
                self.status = self._idle_status()
                self._emit_status()
            return True

    async def _open_voice(self, kind: str, wav_path: str | None = None) -> str | None:
        """Abre uma sessao de voz (microfone ou wav de teste). Retorna erro ou None."""
        try:
            if self.voz == "chatgpt":
                stt = plano.Ditado(self.plano)
            elif self.voz in voz.MODELOS:
                stt = voz.criar(self.voz)
            else:
                stt = make_stt(self.cfg.stt, self.cfg)
        except Exception as exc:
            return f"Voz indisponível: {exc}"
        if missing_key(stt):
            return "Sem chave para transcrição de voz (GEMINI_API_KEY)."
        try:
            if kind == "mic":
                source = MicSource(self._on_level)
            else:
                source = WavFileSource(wav_path or "", None)
            await source.open()
        except Exception as exc:
            with suppress(Exception):
                source.close()
            log.exception("falha ao abrir fonte de voz (%s)", kind)
            return f"Não consegui abrir o microfone: {exc}"
        pipe = Escuta(self, stt, antecipar=self.voz in {"whisper","small"} and early_enabled(self.cfg))

        async def runner() -> None:
            exc_text: str | None = None
            try:
                await pipe.run(source.chunks())
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                exc_text = f"{type(exc).__name__}: {exc}"
                log.exception("voice pipeline falhou")
            finally:
                with suppress(Exception):
                    source.close()
                # Se o runner terminou sozinho (wav de teste ou erro), limpa a sessao
                if self.voice is not None and self.voice.pipe is pipe:
                    self.voice = None
                    self._fala_incompleta()
                    if kind == "mic" and self.mic_on:
                        self.mic_on = False
                        self._set_hearing(None)
                        self.emit({"type": "mic", "on": False})
                        self.emit({"type": "level", "v": 0.0})
                        if self.agent == "idle":
                            self.status = self._idle_status()
                            self._emit_status()
                    elif kind == "wav":
                        self.mic_on = False
                        self._set_hearing(None)
                        self.emit({"type": "mic", "on": False})
                        self.emit({"type": "level", "v": 0.0})
                        if self.agent == "idle":
                            self.status = self._idle_status()
                            self._emit_status()
                    if exc_text:
                        self.notice(f"Voz parou: {exc_text}", "error")

        task = asyncio.create_task(runner(), name=f"voice-{kind}")
        self.voice = VoiceSession(kind=kind, source=source, task=task, pipe=pipe)
        log.info("voz: sessao %s iniciada (%s)", kind, getattr(stt, "name", "stt"))
        return None

    async def voice_off(self, announce: bool = True) -> None:
        async with self._voice_lock:
            sess, self.voice = self.voice, None
            # Desative a entrega de texto antes de aguardar o fechamento da
            # fonte. Uma última resposta de STT pode chegar durante o await.
            was, self.mic_on = self.mic_on, False
            self._set_hearing(None)
            self._fala_incompleta()
            if sess is not None:
                sess.pipe.descartar()
                if not sess.task.done():
                    sess.task.cancel()
                    with suppress(Exception):
                        await asyncio.wait_for(asyncio.gather(sess.task, return_exceptions=True), timeout=2.0)
                with suppress(Exception):
                    sess.source.close()
            if announce and was:
                self.emit({"type": "mic", "on": False})
            self.emit({"type": "level", "v": 0.0})
            if self.agent == "idle":
                self.status = self._idle_status()
                self._emit_status()

    async def debug_voice_wav(self, path: str) -> None:
        if not self.debug:
            self.notice("Comando de teste disponível só com SKYDIVE_DEBUG=1.", "warn")
            return
        if not os.path.isfile(path):
            self.notice(f"Arquivo WAV não encontrado: {path}", "error")
            return
        await self.voice_off(announce=False)
        # pausa o microfone real, se estava ligado
        self._set_hearing(None)
        self.emit({"type": "mic", "on": True})
        err = await self._open_voice("wav", path)
        if err:
            self.mic_on = False
            self.emit({"type": "mic", "on": False, "error": err})
            self.notice(err, "error")
            return
        self.mic_on = True
        if self.agent == "idle":
            self.status = self._idle_status()
            self._emit_status()


# --------------------------------------------------------------------------
# HTTP / WebSocket
# --------------------------------------------------------------------------
def build_app(service: AgentService):
    @asynccontextmanager
    async def lifespan(app):
        await service.start()
        # O fechamento do pipe pelo WPF encerra o serviço até após uma falha da janela.
        async def observar():
            # Uma leitura bloqueante do pipe pode travar a inicialização
            # de DLLs do NumPy e do áudio. Consulte sem bloquear o handle.
            import msvcrt
            canal = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdin.fileno()))
            disponivel = ctypes.c_ulong()
            while ctypes.windll.kernel32.PeekNamedPipe(canal, None, 0, None, ctypes.byref(disponivel), None):
                if disponivel.value:
                    break
                await asyncio.sleep(.25)
            service.uvicorn_server.should_exit = True
        vigia = asyncio.create_task(observar())
        try:
            yield
        finally:
            vigia.cancel()
            await asyncio.gather(vigia, return_exceptions=True)
            await service.stop()

    async def health(_request):
        return JSONResponse(
            {
                "app": APP_ID,
                "ok": bool(service.initialized),
                "init_error": service.init_error,
                "version": 2,
                "agent": service.agent,
                "busy": service.is_busy(),
                "mic": service.mic_on,
            }
        )

    async def ws_endpoint(websocket: WebSocket):
        sub = websocket.scope.get("subprotocols", [])
        if (websocket.headers.get("origin") != "http://127.0.0.1:8765" or len(sub) != 1
                or not hmac.compare_digest(sub[0].encode(), CHAVE.encode())):
            await websocket.close(code=1008)
            return
        await websocket.accept(subprotocol=CHAVE)
        service.hub.clients.add(websocket)
        try:
            await websocket.send_text(json.dumps(service.snapshot(), ensure_ascii=False))
        except Exception:
            service.hub.clients.discard(websocket)
            return
        try:
            while True:
                raw = await websocket.receive_text()
                try:
                    data = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                await handle_ws(service, data)
        except WebSocketDisconnect:
            pass
        except Exception:
            log.exception("erro no websocket")
        finally:
            service.hub.clients.discard(websocket)
            if not service.hub.clients:
                await service.voice_off()
                if service.is_busy():
                    await service.request_stop("Painel desconectado")

    app = Starlette(
        routes=[
            Route("/api/health", health),
            WebSocketRoute("/ws", ws_endpoint),
        ],
        lifespan=lifespan,
    )
    return app


async def handle_ws(service: AgentService, data: dict) -> None:
    typ = data.get("type")
    if typ == "painel_pronto":
        service.painel_pronto.set()
    elif typ in ("configurar","atualizar","entrar"):
        if service.is_busy() or service.mic_on or service.ocupado or service.login:
            service.notice("Aguarde a tarefa terminar e desligue o microfone para alterar as opções.", "warn")
        elif typ == "entrar":
            service.login = asyncio.create_task(service.entrar())
        elif typ == "atualizar":
            await service.carregar_conta()
        else:
            try:
                nova = data.get("chaveGemini", "")
                usa_gemini = "gemini" in (data.get("modelo"), data.get("voz"))
                anterior = os.environ.get("GEMINI_API_KEY", "")
                if usa_gemini and nova:
                    if not isinstance(nova, str) or not re.fullmatch(r"[A-Za-z0-9_-]{20,256}", nova):
                        service.notice("Confira a chave da API do Gemini.", "warn")
                        return
                    os.environ["GEMINI_API_KEY"] = nova
                if usa_gemini and not os.getenv("GEMINI_API_KEY"):
                    service.notice("Insira sua chave do Gemini em Conta e voz.", "warn")
                    return
                try:
                    salvo = service.configurar(data.get("modelo"),data.get("voz"),True,data.get("rapido"))
                    if salvo and usa_gemini and nova:
                        chave.salvar(ARQUIVO_GEMINI, nova)
                except Exception:
                    if usa_gemini and nova:
                        os.environ["GEMINI_API_KEY"] = anterior
                        await service.carregar_conta()
                    raise
                if not salvo and usa_gemini and nova:
                    os.environ["GEMINI_API_KEY"] = anterior
                if salvo:
                    service.emit({"type":"salvo"})
                else:
                    service.notice("Essa combinação não está disponível. Atualize a conta.", "warn")
            except Exception:
                service.notice("Não consegui salvar as preferências.", "error")
        service.emit(service.snapshot())
    elif typ in {"submit", "pause", "resume"}:
        log.info("Entrada do painel: %s", typ)
        seq = data.get("seq")
        if seq is not None and (not service.is_busy() or seq != service.run_seq):
            service.notice("Essa tarefa já terminou.", "warn")
            return
        if typ == "pause":
            service.pausar(service.direcao)
        elif typ == "resume":
            await service.retomar()
        else:
            text = str(data.get("text") or "")
            if text.strip():
                if not service.is_busy() and service.voice:
                    service.voice.pipe.descartar()
                await service.start_task(text, "text")
    elif typ == "mic":
        want = bool(data.get("on"))
        log.info("Microfone solicitado pelo painel: %s", want)
        if want and (not service.provider or service.ocupado or service.login):
            service.notice("Verifique a conta e o modo de voz.", "warn")
            service.emit({"type":"mic","on":False})
        elif want:
            await service.voice_on()
        else:
            await service.voice_off()
    elif typ == "stop":
        if not await service.request_stop("Parado por você"):
            service.notice("Nada em execução agora.", "info")
    elif typ == "set_auto_compact":
        service.auto_compact = bool(data.get("on"))
        if not service.auto_compact and service.compact_active:
            service._safe_expand()
            service.compact_active = False
            service.emit({"type": "compact", "on": False})
    elif typ == "ping":
        service.emit({"type": "pong"})
    elif typ == "quit":
        service.notice("Encerrando o Skydive Freefall…", "info")
        service._safe_expand()
        loop = asyncio.get_running_loop()

        def _bye():
            server = service.uvicorn_server
            if server is not None:
                server.should_exit = True
            else:
                os._exit(0)

        loop.call_later(0.25, _bye)
    elif typ == "get_snapshot":
        service.emit(service.snapshot())


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Skydive Freefall")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args(argv)
    global DEBUG
    DEBUG = DEBUG or args.debug

    _setup_logging()
    log.info("iniciando servidor na porta %s (debug=%s, wait_cap=%sms, settle=%ss)", args.port, DEBUG, WAIT_CAP_MS, SETTLE_S)

    try:
        cfg = load_config(None, overrides=OVERRIDES)
    except Exception:
        log.exception("config invalida")
        raise

    service = AgentService(cfg, debug=DEBUG)
    app = build_app(service)

    import uvicorn

    config = uvicorn.Config(
        app,
        host=HOST,
        port=args.port,
        log_level="warning",
        access_log=False,
        lifespan="on",
        ws_ping_interval=20,
        ws_ping_timeout=20,
        timeout_graceful_shutdown=3,
    )
    server = uvicorn.Server(config)
    service.uvicorn_server = server
    app.state.uvicorn_server = server
    try:
        # Reserva a porta antes de avisar ao WPF. Um servidor legado pode estar em 8765.
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as canal:
            canal.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            try:
                canal.bind((HOST,args.port))
            except OSError:
                canal.bind((HOST,0))
            canal.setblocking(False)
            print(json.dumps({"porta":canal.getsockname()[1],"sessao":CHAVE}),flush=True)
            server.run(sockets=[canal])
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

