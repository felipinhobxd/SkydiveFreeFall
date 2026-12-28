"""Captura de baixa latência no monitor selecionado pelo Freefall."""
from collections import deque
from contextlib import suppress
import logging
import os
from pathlib import Path
import sys
import threading
import time
import statistics

from PIL import Image, ImageChops
from freefall.capture.gate import downscale, encode_jpeg
from freefall.capture.capturer import Capturer
from freefall.capture.backends import MSSBackend
from freefall.types import Frame

log = logging.getLogger("skydive")


class Filtro:
    """Uma mudança localizada também conta, mesmo se a média global for baixa."""
    def __init__(self):
        self.anterior = None

    def comparar(self, imagem):
        mini = imagem.reduce(8)
        if self.anterior is None or self.anterior.size != mini.size:
            return mini, True, 255.0
        # O máximo por canal detecta inclusive mudanças de cor com a mesma luminância.
        r, g, b = ImageChops.difference(mini, self.anterior).split()
        hist = ImageChops.lighter(r, ImageChops.lighter(g,b)).histogram()
        media = sum(i*n for i,n in enumerate(hist))/sum(hist)
        mudou = media >= 1.5 or sum(hist[12:]) >= 5 or sum(hist[56:]) >= 2
        return mini, mudou, media


class Captura(Capturer):
    """Cria o dispositivo, lê os buffers e libera os recursos na mesma thread."""
    def __init__(self,*args,**kw):
        super().__init__(*args,**kw)
        self.ativa = threading.Event()
        self.acordar = threading.Event()
        self.forcar = threading.Event()
        self.filtro = Filtro()
        self.gpu = self.mss = self.imagem = None
        self.tempos = deque(maxlen=90)
        self.inicio = self.clock.now()
        self.motor = "MSS"
        self._ultimo = None
        self._total = 0

    def _iniciar_gpu(self):
        vendor = Path(__file__).resolve().parent.parent / "gpu"
        if not (self.display.is_main and isinstance(self.backend,MSSBackend)
                and vendor.exists() and os.environ.get("SKYDIVE_GPU") != "0"):
            return
        try:
            if str(vendor) not in sys.path:
                sys.path.insert(0,str(vendor))
            import dxcam
            self.gpu = dxcam.create(backend="dxgi", output_color="BGRA",
                                    processor_backend="numpy",max_buffer_len=2)
            self.motor = "DXGI"
        except Exception as e:
            log.info("Captura por MSS (%s)",type(e).__name__)

    def _liberar_gpu(self):
        if self.gpu is not None:
            with suppress(Exception):
                self.gpu.release()
            self.gpu = None
        self.motor = "MSS"

    def _ler(self):
        d = self.display
        if self.gpu is not None:
            try:
                buf = self.gpu.grab(copy=False, new_frame_only=True)
                if buf is not None:
                    h,w = buf.shape[:2]
                    if (w,h) != (d.width_pt,d.height_pt):
                        raise ValueError("Dimensões DXGI diferentes do monitor escolhido")
                    return downscale(Image.frombytes("RGB",(w,h),buf,"raw","BGRX"),self.max_edge)
                if self.imagem is not None:
                    return self.imagem
            except Exception as e:
                log.info("DXGI indisponível (%s). Alternando para MSS.",type(e).__name__)
                self._liberar_gpu()
        if isinstance(self.backend,MSSBackend):
            import mss
            if self.mss is None:
                self.mss = mss.MSS()
            reg = dict(left=int(d.x),top=int(d.y),width=int(d.width_pt),height=int(d.height_pt))
            shot = self.mss.grab(reg)
            return downscale(Image.frombytes("RGB",shot.size,shot.raw,"raw","BGRX"),self.max_edge)
        return self.backend.grab(d,self.max_edge)

    def capture_once(self):
        t = self.clock.now()
        forcar = self.forcar.is_set()
        if forcar:
            self.forcar.clear()
        imagem = self._ler()
        depois = self.clock.now()
        self.stats["grabs"] += 1
        self._total += 1
        self.stats["grab_ms"] = (depois-t)*1000
        ult = self._ultimo
        igual = imagem is self.imagem
        self.imagem = imagem
        if igual:
            mini, mudou, diferenca = self.filtro.anterior, False, 0.0
        else:
            mini, mudou, diferenca = self.filtro.comparar(imagem)
        # Atualizar a idade não equivale a confirmar uma reação do aplicativo.
        if ult and not mudou and not forcar and t-ult.t < .25:
            ult.meta["verified_t"] = t
            self.ring.notify()
            return None
        self.filtro.anterior = mini
        # Se um quadro foi descartado por ruído, o próximo heartbeat deve incluir
        # as mudanças pequenas acumuladas, mesmo que o desktop tenha parado.
        jpeg = ult.jpeg if ult and igual and self._codificada is imagem else encode_jpeg(imagem,self.jpeg_quality)
        self._codificada = imagem
        fim = self.clock.now()
        self.stats["encode_ms"] = (fim-depois)*1000
        if not igual:
            self.tempos.append((fim-t)*1000)
        frame = Frame(jpeg,imagem.width,imagem.height,t,display=self.display,changed=mudou,diff=diferenca,
                      meta=dict(backend=self.motor,grab_ms=self.stats["grab_ms"],encode_ms=self.stats["encode_ms"]))
        self._ultimo = frame
        self.ring.push(frame)
        self.stats["kept"] += 1
        return frame

    def metricas(self):
        tempos = tuple(self.tempos)
        return dict(motor=self.motor,ms=round(statistics.median(tempos),1) if tempos else None,
                    fps=round(self._total/max(.001,self.clock.now()-self.inicio),1) if self._total>=10 else None)

    async def atualizar(self, limite=.65):
        # Solicitar uma leitura posterior ao evento, sem esperar o próximo intervalo.
        t = self.clock.now()
        self.forcar.set()
        self.ativa.set()
        self.acordar.set()
        frame = await self.ring.wait_for(lambda f: f.t >= t,timeout=limite)
        if frame is None:
            raise RuntimeError("A captura não atualizou a tempo. Nenhum clique foi enviado.")
        return frame

    def pausar(self):
        self.ativa.clear()
        self.acordar.set()

    def _run(self):
        try:
            self._iniciar_gpu()
            log.info("Captura pronta: %s",self.motor)
            while not self._stop.is_set():
                if not self.ativa.is_set():
                    self.imagem = self._codificada = self._ultimo = None
                    self.filtro = Filtro()
                    self._total = 0
                    self.tempos.clear()
                    self.acordar.wait()
                    self.acordar.clear()
                    self.inicio = self.clock.now()
                    continue
                inicio = time.monotonic()
                try:
                    self.capture_once()
                except Exception as e:
                    self.last_error = str(e)
                    self.stats["errors"] += 1
                    self.pausar()
                    if self.on_capture_lost:
                        self.on_capture_lost()
                    continue
                self.acordar.wait(max(0,1/self.fps-(time.monotonic()-inicio)))
                self.acordar.clear()
        finally:
            self._liberar_gpu()
            if self.mss is not None:
                self.mss.close()

    def stop(self):
        self._stop.set()
        self.acordar.set()
        super().stop()

