"""Pausa da entrada do Windows e detecção de correções faladas em tempo real."""

import asyncio
import os
import threading
from dataclasses import dataclass, field

from freefall.audio.early import EarlyTranscriber
from freefall.audio.utterance import clean_transcript
from freefall.audio.vad import EnergyVAD, rms_dbfs


@dataclass
class Direcao:
    """Cada tarefa tem um bloqueio próprio. Só o hook escreve de outra thread."""
    seq: int
    bloqueio: threading.Event = field(default_factory=threading.Event)
    seguir: asyncio.Event = field(default_factory=asyncio.Event)
    preparo: asyncio.Task | None = None
    plano: asyncio.Task | None = None
    correcoes: list[str] = field(default_factory=list)
    iniciada: bool = False
    # Ate este instante (time.monotonic) mexer o mouse nao pausa a tarefa:
    # evita que o tremor do usuario ao soltar o Enter/clicar em Continuar
    # interrompa o primeiro turno antes de o agente agir.
    graca_ate: float = 0.0

    def __post_init__(self):
        self.seguir.set()

    def pedido(self, original):
        if not self.correcoes:
            return original
        return (original + "\nCorreções do usuário, em ordem. A mais recente substitui "
                "as partes incompatíveis dos pedidos anteriores.\n" + "\n".join(self.correcoes))


class Escuta:
    """O detector local continua lendo áudio mesmo enquanto o STT processa uma frase.

    Uma fala trava as ações no início, mas só o texto final pode trocar o plano.
    Pausas curtas dentro da frase invalidam a prévia. Quando há duas frases
    sobrepostas à transcrição, aguarda as duas para não agir sobre a primeira.
    """
    def __init__(self, servico, stt, antecipar):
        self.servico = servico
        self.stt = stt
        self.antecipar = antecipar
        self.geracao = 0
        self.numero = 0
        self.tarefas = set()
        self.fila = asyncio.Lock()
        self.partes = []
        self.antecipada = None
        self.parcial = None
        self.ultimo_texto = ""

    def _mostrar(self, texto=""):
        if self.ultimo_texto != texto:
            self.ultimo_texto = texto
            self.servico.emit({"type": "hearing", "text": texto, "partial": True})

    def _cancelar_parcial(self):
        if self.parcial:
            self.parcial.cancel()
            self.parcial = None

    async def _rascunho(self, inicio, pcm, taxa):
        """Só envia ao painel. Nenhum fragmento passa ao executor ou ao histórico."""
        try:
            texto = clean_transcript(await self.stt.parcial(pcm, taxa))
            if (texto and inicio[:2] == (self.geracao, self.numero)
                    and self.parcial is asyncio.current_task()):
                self._mostrar(texto[-240:])
        except Exception:
            # A transcrição completa é independente e comunica os próprios erros.
            pass

    def _mostrar_antecipada(self, inicio, tarefa, vad):
        # Só a prévia que ainda cobre toda a fala pode substituir o rascunho.
        previa = self.antecipada
        if (inicio[:2] != (self.geracao, self.numero) or previa is None
                or previa._task is not tarefa or not previa._valid or tarefa.cancelled()
                or tarefa.exception() is not None):
            return
        texto = clean_transcript(tarefa.result() or "")
        if texto:
            self._cancelar_parcial()
            self._mostrar(texto[-240:])
            if not os.getenv("SKYDIVE_VAD_HANGOVER_MS") and self.servico.eh_parada(texto):
                # Só uma ordem isolada de parada pode encurtar esta pausa.
                # Ações comuns precisam dar tempo a uma possível correção.
                vad.hangover_ms = 330

    def descartar(self):
        # Uma parada, envio pelo teclado ou mic desligado invalida o áudio
        # anterior, mesmo que o serviço de voz ignore a solicitação de cancelar.
        self.geracao += 1
        self.partes.clear()
        self._cancelar_parcial()
        self._mostrar()
        if self.antecipada:
            self.antecipada.cancel()
            self.antecipada = None
        for tarefa in self.tarefas:
            if tarefa is not asyncio.current_task():
                tarefa.cancel()

    async def run(self, blocos):
        vad = None
        inicio = None
        espera = os.getenv("SKYDIVE_VAD_HANGOVER_MS")
        amostras = 0
        local = getattr(self.stt, "name", "").startswith("whisper:")
        ao_vivo = self.antecipar and getattr(self.stt, "rascunho", None) is not None
        try:
            if hasattr(self.stt, "ligar"):
                self.stt.ligar()
            async with asyncio.TaskGroup() as grupo:
                def concluir(pcm):
                    nonlocal inicio
                    self._cancelar_parcial()
                    previa, self.antecipada = self.antecipada, None
                    if inicio is not None and inicio[0] == self.geracao:
                        t = grupo.create_task(self._final(inicio, pcm, vad.rate, previa))
                        self.tarefas.add(t)
                        t.add_done_callback(self.tarefas.discard)
                    inicio = None

                async for pcm, taxa in blocos:
                    if vad is None:
                        vad = EnergyVAD(rate=taxa, start_ms=90, min_db=-51, margin_db=10)
                    if inicio:
                        amostras += len(pcm) // 2
                        if (vad.hangover_ms == 330 and not espera
                                and rms_dbfs(pcm) > max(vad.min_db, vad.noise_db + vad.margin_db)):
                            vad.hangover_ms = 750
                    if inicio and not espera and vad.hangover_ms == 750:
                        # Em "Corrigindo... escreva só obrigado", a primeira palavra
                        # pode vir isolada. Dê margem à continuação depois de uma
                        # interjeição curta. A pausa do teclado já aconteceu no start.
                        if (amostras * 1000 >= taxa * 700
                                and rms_dbfs(pcm) > max(vad.min_db, vad.noise_db + vad.margin_db)):
                            vad.hangover_ms = 500
                    for evento in vad.feed(pcm, emit_speech=False):
                        if evento.kind == "start":
                            self.numero += 1
                            self._mostrar()
                            # É a tarefa vigente no início da fala que pode
                            # recebê-la. Uma transcrição atrasada não cria outra.
                            alvo = self.servico.iniciar_fala()
                            inicio = self.geracao, self.numero, alvo
                            amostras = int(taxa * vad.start_ms / 1000)
                            proxima = int(taxa * .54)
                            vad.hangover_ms = int(espera or 750)
                            if hasattr(self.stt, "preparar"):
                                self.stt.preparar()
                            if self.antecipar:
                                self.antecipada = EarlyTranscriber(
                                    self.stt, taxa, noise_db=vad.noise_db,
                                    pause_ms=60 if local else 180,
                                    margin_db=vad.margin_db, min_db=vad.min_db)
                        elif evento.kind == "end":
                            concluir(evento.pcm)
                    if self.antecipada is not None:
                        previa = self.antecipada
                        anterior = previa._task
                        previa.feed(pcm, vad.utterance)
                        if ao_vivo and inicio:
                            if previa._task is not anterior and previa._task is not None:
                                previa._task.add_done_callback(
                                    lambda t, origem=inicio: self._mostrar_antecipada(origem, t, vad))
                            # Limite a frequência e o custo em ditados compridos.
                            if (amostras >= proxima and not previa._valid
                                    and (not self.parcial or self.parcial.done())
                                    and rms_dbfs(pcm) > max(vad.min_db, vad.noise_db + vad.margin_db)):
                                self.parcial = grupo.create_task(
                                    self._rascunho(inicio, vad.utterance()[-192000:], taxa))
                                proxima = amostras + int(taxa * (.84 if amostras < 3*taxa else 1.35))
                if vad:
                    for evento in vad.flush():
                        concluir(evento.pcm)
        finally:
            self.descartar()
            if hasattr(self.stt, "fechar"):
                await self.stt.fechar()

    async def _final(self, inicio, pcm, taxa, previa):
        geracao, numero, alvo = inicio
        try:
            async with self.fila:
                if geracao != self.geracao:
                    return
                s = self.servico
                s.emit({"type": "transcrevendo", "on": True})
                try:
                    texto = await previa.take() if previa else None
                    if texto is None:
                        texto = await self.stt.transcribe(pcm, taxa)
                    texto = clean_transcript(texto or "")
                except Exception as erro:
                    if geracao == self.geracao:
                        s._voice_stt_error(erro)
                    texto = ""
                finally:
                    s.emit({"type": "transcrevendo", "on": False})
                if geracao != self.geracao:
                    return
                if numero == self.numero:
                    self._mostrar()
                self.partes.append(texto)
                # "Pare" isolado tem prioridade mesmo com outra fala chegando.
                if s.eh_parada(texto):
                    self.partes.clear()
                    await s.concluir_fala(alvo, texto)
                elif numero == self.numero:
                    partes, self.partes = self.partes, []
                    await s.concluir_fala(alvo, " ".join(partes) if all(partes) else "")
        finally:
            if previa:
                previa.cancel()

