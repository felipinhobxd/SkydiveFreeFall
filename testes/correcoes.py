"""Provas locais de interrupção sem conta, microfone, captura ou entrada reais."""

import asyncio
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge"))
import servidor as s
from freefall.act.backend import DryRunBackend
from freefall.providers.base import StreamTiming
from freefall.types import Frame, DisplayGeometry

# Blocos de 30 ms. A transcrição é controlada pelo teste, o VAD é real.
VOZ = b"\x00\x10" * 480
SILENCIO = b"\x00\x00" * 480


async def ate(condicao):
    async with asyncio.timeout(3):
        while not condicao():
            await asyncio.sleep(.002)


class Audio:
    def __init__(self):
        self.fila = asyncio.Queue()

    async def open(self):
        pass

    def close(self):
        self.fila.put_nowait(None)

    async def chunks(self):
        while bloco := await self.fila.get():
            yield bloco, 16000

    def enviar(self, fala, silencio):
        for bloco in [VOZ] * fala + [SILENCIO] * silencio:
            self.fila.put_nowait(bloco)


class DitadoSimulado:
    def __init__(self):
        self.respostas = asyncio.Queue()
        self.chamadas = 0

    async def transcribe(self, pcm, taxa):
        self.chamadas += 1
        item = await self.respostas.get()
        if isinstance(item, Exception):
            raise item
        return item


class ModeloSimulado:
    name = "teste"
    coordinate_space = "pixels"

    def __init__(self):
        self.planos = []
        self.entrada = ""
        self.cancelado = False

    async def stream(self, mensagens, images, **kwargs):
        self.timing = StreamTiming()
        self.planos.append((mensagens[-1].content, images[0].seq))
        if len(self.planos) == 1:
            try:
                if self.entrada:
                    yield self.entrada
                await asyncio.Event().wait()
            finally:
                self.cancelado = True
        else:
            yield 'done "Correção aplicada."\n'


class Correcoes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.audio, self.stt = Audio(), DitadoSimulado()
        self.msgs = []
        self.foco = 133
        self.m = ModeloSimulado()
        self.servico = servico = s.AgentService(s.load_config(None, overrides=s.OVERRIDES))
        servico.loop = asyncio.get_running_loop()
        servico.tasks = s.TaskStore()
        servico.provider = self.m
        servico.voz = "whisper"
        servico.exec_backend = DryRunBackend()
        self.eventos = servico.exec_backend.posted
        servico.ring = s.FrameRing()
        servico.emit = self.msgs.append
        servico._printer = lambda linha: None

        async def atualizar(**kw):
            d = DisplayGeometry(1, 0, 0, 640, 360, 1, True)
            return servico.ring.push(Frame(b"", 640, 360, servico.clock.now(), display=d))

        servico.capturer = SimpleNamespace(atualizar=atualizar, pausar=lambda: None, metricas=lambda: {})
        servico.initialized = True
        for alvo, chave, valor in (
            (s, "MicSource", lambda cb: self.audio),
            (s, "cursor_position", lambda: (15, 15)),
            (s.voz, "criar", lambda modo: self.stt),
            (s.precisao, "PAINEL", 0),
            (s.precisao, "user", SimpleNamespace(GetForegroundWindow=lambda: self.foco)),
            (s.precisao.Cerebro, "acting", lambda self: nullcontext()),
        ):
            self.enterContext(patch.object(alvo, chave, valor))
        self.assertTrue(await servico.voice_on())
        self.assertTrue(await servico.start_task("Faça um rascunho com texto azul."))

    async def asyncTearDown(self):
        a = self.servico
        if a.is_busy():
            await a.request_stop()
            await asyncio.wait_for(a.run_task, 2)
        await a.voice_off()
        a._cancel_idle_timers()
        a.tasks.close()

    async def ws(self, tipo, **kw):
        await s.handle_ws(self.servico, dict(type=tipo, seq=self.servico.run_seq, **kw))

    async def final(self, estado="done"):
        a = self.servico
        await asyncio.wait_for(a.run_task, 3)
        self.assertEqual(len(a.history), 1)
        self.assertEqual(a.history[0]["status"], estado, a.history)
        for tipo in ("task_start", "result"):
            self.assertEqual(sum(m["type"] == tipo for m in self.msgs), 1)

    async def test_voz_na_digitacao(self):
        self.m.entrada = 'type "abcdefghijklmnopqrstuvwxyz0123456789"\npress return\n'
        await ate(lambda: self.eventos)
        self.audio.enviar(3, 0)
        await ate(lambda: self.servico.phase == "listening" and self.m.cancelado)
        qtd = len(self.eventos)
        self.assertTrue(0 < qtd < 36)
        self.assertFalse(self.stt.chamadas)
        self.assertTrue(self.servico.is_busy())
        self.audio.enviar(5, 26)
        await ate(lambda: self.stt.chamadas)
        self.assertEqual(len(self.eventos), qtd)
        self.stt.respostas.put_nowait("Troque por verde")
        await self.final()
        self.assertEqual(len(self.eventos), qtd)
        self.assertTrue(all(e.kind == "unicode" for e in self.eventos))
        antigo, novo = self.m.planos
        self.assertIn("azul", novo[0])
        self.assertIn("Troque por verde", novo[0])
        self.assertGreater(novo[1], antigo[1])

    async def test_mouse_texto_foco(self):
        await ate(lambda: self.m.planos)
        a = self.servico
        self.assertEqual(a.snapshot()["snapshot"]["seq"], 1)
        # O grace pós-envio ignora só o tremor do mouse; para simular o
        # usuário movendo a janela neste teste, desliga o grace.
        a.direcao.graca_ate = 0.0
        a._entrada_real("mouse_move", None, 0)
        await ate(lambda: a.phase == "paused" and self.m.cancelado)
        with patch.object(s.precisao, "PAINEL", 900):
            await self.ws("submit", text="Na verdade, vermelho")
            self.assertIn({"type": "retomar", "seq": 1}, self.msgs)
            await asyncio.sleep(.05)
            self.assertEqual(len(self.m.planos), 1)
            await self.ws("painel_pronto")
            await self.final()
        self.assertIn("vermelho", self.m.planos[-1][0])
        await self.ws("submit", text="Correção vencida")
        self.assertEqual(a.run_seq, 1)
        self.assertFalse(a.is_busy())

    async def test_ctrl_alt_m_na_digitacao(self):
        self.m.entrada = 'type "abcdefghijklmnopqrstuvwxyz0123456789"\npress return\n'
        await ate(lambda: self.eventos)
        a = self.servico
        monitor = s.UserInputMonitor(a.killswitch, on_user_input=a._entrada_real)
        monitor.handle("key_down", 0xA2, True)  # Ctrl do agente
        self.assertFalse(a.direcao.bloqueio.is_set())
        qtd = len(self.eventos)
        monitor.handle("key_down", 0xA2, False)  # Ctrl esquerdo físico
        self.assertTrue(a.direcao.bloqueio.is_set())
        for tecla in (0xA4, 0x4D):
            monitor.handle("key_down", tecla, False)
        await ate(lambda: a.phase == "paused" and self.m.cancelado)
        self.assertEqual(len(self.eventos), qtd)
        self.stt.respostas.put_nowait("Verde")
        self.audio.enviar(6, 26)
        await self.final()
        self.assertIn("Verde", self.m.planos[-1][0])

    async def test_interrupcao_na_captura_e_foco_no_app(self):
        await ate(lambda: self.m.planos)
        a = self.servico
        await self.ws("pause")
        await ate(lambda: self.m.cancelado)
        capturando = asyncio.Event()
        cancelada = asyncio.Event()

        async def captura_pendente(**kw):
            try:
                capturando.set()
                await asyncio.Event().wait()
            finally:
                cancelada.set()

        with patch.object(a.capturer, "atualizar", captura_pendente):
            await self.ws("resume")
            await ate(capturando.is_set)
            await self.ws("pause")
            await ate(cancelada.is_set)
        with patch.object(s.precisao, "PAINEL", self.foco):
            await self.ws("resume")
            await self.ws("painel_pronto")
            await ate(lambda: a.phase == "paused")
            self.assertEqual(len(self.m.planos), 1)
            self.foco = 444
            await self.ws("submit", text="Ajuste final")
            await self.ws("painel_pronto")
            await self.final()
        self.assertIn("Ajuste final", self.m.planos[-1][0])

    async def test_esc_com_transcricao_pendente(self):
        await ate(lambda: self.m.planos)
        self.audio.enviar(6, 26)
        await ate(lambda: self.stt.chamadas)
        a = self.servico
        monitor = s.UserInputMonitor(a.killswitch, on_kill=a._on_kill_pressed)
        monitor.handle("key_down", 27, False, 1)
        monitor.handle("key_down", 27, False, 1.3)
        await self.final("stopped")
        self.stt.respostas.put_nowait("Não executar")
        await asyncio.sleep(.03)
        self.assertFalse(a.is_busy())
        self.assertEqual(len(self.m.planos), 1)

    async def test_pausa_depois_de_uma_interjeicao(self):
        await ate(lambda: self.m.planos)
        self.stt.respostas.put_nowait("Corrigindo.")
        self.audio.enviar(18, 19)  # 540 ms de fala, depois uma pausa de 570 ms
        await ate(lambda: self.servico.phase == "listening" and self.m.cancelado and self.stt.chamadas == 1)
        self.assertEqual(self.servico.voice.pipe.numero, 1)
        self.assertEqual(len(self.m.planos), 1)
        self.audio.enviar(30, 18)  # continuação e silêncio final de 540 ms
        self.stt.respostas.put_nowait("Corrigindo, escreva apenas obrigado.")
        await self.final()
        self.assertEqual(self.servico.voice.pipe.numero, 1)
        self.assertIn("escreva apenas obrigado", self.m.planos[-1][0])

    async def test_voz_sobreposta(self):
        await ate(lambda: self.m.planos)
        self.audio.enviar(6, 26)
        await ate(lambda: self.stt.chamadas)
        self.audio.enviar(6, 26)
        await ate(lambda: self.servico.voice.pipe.numero == 2)
        self.stt.respostas.put_nowait("Troque o título")
        await ate(lambda: self.stt.chamadas == 2)
        self.assertEqual(len(self.m.planos), 1)
        self.stt.respostas.put_nowait("para verde")
        await self.final()
        self.assertIn("Troque o título para verde", self.m.planos[-1][0])

    async def test_ruido_curto_e_falha(self):
        await ate(lambda: self.m.planos)
        self.audio.enviar(2, 19)
        await asyncio.sleep(.03)
        self.assertFalse(self.m.cancelado)
        self.stt.respostas.put_nowait("[BLANK_AUDIO]")
        self.stt.respostas.put_nowait(OSError("STT indisponível"))
        self.audio.enviar(7, 26)
        await ate(lambda: self.servico.phase == "paused")
        self.assertEqual(len(self.m.planos), 1)
        self.assertFalse(self.eventos)
        await self.ws("resume")
        await self.final()

    async def test_microfone_desligado_durante_fala(self):
        await ate(lambda: self.m.planos)
        self.audio.enviar(4, 0)
        await ate(lambda: self.servico.phase == "listening")
        await self.ws("mic", on=False)
        self.assertEqual(self.servico.phase, "paused")
        self.assertFalse(self.servico.mic_on)
        await self.ws("stop")
        await self.final("stopped")

    async def test_microfone_desligado_antes_do_retorno_do_stt(self):
        await ate(lambda: self.m.planos)
        iniciado = asyncio.Event()

        async def tardio(pcm, taxa):
            try:
                iniciado.set()
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                # Simula uma resposta que chega mesmo após o cancelamento.
                return "Não executar"

        self.stt.transcribe = tardio
        self.audio.enviar(8, 26)
        await ate(iniciado.is_set)
        await self.ws("mic", on=False)
        self.assertEqual(self.servico.phase, "paused")
        self.assertEqual(len(self.m.planos), 1)
        await self.ws("resume")
        await self.final()
        self.assertNotIn("Não executar", self.m.planos[-1][0])

    async def test_pare_por_voz(self):
        await ate(lambda: self.m.planos)
        self.stt.respostas.put_nowait("Pare agora!")
        self.audio.enviar(8, 26)
        await self.final("stopped")
        self.assertEqual(len(self.m.planos), 1)

    async def test_cancelar_antes_da_primeira_acao(self):
        await self.ws("stop")
        await self.final("stopped")
        self.assertFalse(self.eventos)


if __name__ == "__main__":
    unittest.main(verbosity=2)

