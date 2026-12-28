"""Testes isolados. Não capturam tela, não enviam entrada nem usam a conta."""
import asyncio
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from PIL import Image, ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"bridge"))
import servidor as s
import precisao as p
from captura import Filtro
from freefall.capture.gate import ChangeGate
from freefall.act.backend import DryRunBackend
from freefall.types import DisplayGeometry
from freefall.providers.base import StreamTiming

class Controle:
    usa_controles = True
    name = "controle-simulado"
    coordinate_space = "pixels"
    chamado = False
    async def stream(self,messages,**kwargs):
        self.chamado = True
        assert self.atalho, "Apenas caminhos locais são permitidos neste teste"
        self.timing = StreamTiming()
        yield self.atalho


class Tela:
    name = "simulada"
    def __init__(self):
        self.im = Image.new("RGB",(640,360),"white")
        ImageDraw.Draw(self.im).rectangle((270,130,310,170),fill="navy")
    def grab(self,*args):
        return self.im


def verificar():
    for origem,tamanho in ((0,1920),(0,1080),(-2560,2560),(1920,3840)):
        for pixel in range(tamanho):
            assert p.eixo(pixel+origem+.5,origem,tamanho)*tamanho//65536 == pixel
    img = Image.new("RGB",(1920,1080),"white")
    filtro,antigo = Filtro(),ChangeGate()
    filtro.anterior=filtro.comparar(img)[0]
    antigo.check(img,0)
    ImageDraw.Draw(img).rectangle((411,822,426,837),fill="black")
    assert not antigo.check(img,.05)[1] and filtro.comparar(img)[1]
    alvo = {(45,12):{"tipo":"Button","nome":"Configurações"}}
    assert p.atalho("Clique no botão configurações!",alvo).startswith("click 45 12")
    assert p.atalho("Mova o mouse até o botão Configurações",alvo).startswith("move 45 12")
    assert not p.atalho("Clique em configurações e depois apague",alvo)
    assert not p.atalho("Clique em excluir",{(1,2):dict(tipo="Button",nome="Excluir")})
    print("OK · DPI, monitores, variações locais e comandos literais")


def verificar_falas():
    alvos = {
        (45,12):dict(tipo="Button",nome="Configurações"),
        (80,17):dict(tipo="TabItem",nome="Favoritos"),
        (92,40):dict(tipo="TabItem",nome="Aba de Histórico"),
        (41,36):dict(tipo="Button",nome="Preferências"),
        (23,15):dict(tipo="Hyperlink",nome="Ajuda"),
        (56,24):dict(tipo="Button",nome="Excluir"),
    }
    for frase, comando in (
        ("Por favor, clique nas configurações.", "click 45 12"),
        ("Clicar nos favoritos", "click 80 17"),
        ("Clica na aba de histórico!", "click 92 40"),
        ("Clique em Preferências, por favor.", "click 41 36"),
        ("Clique no ícone de configurações por favor", "click 45 12"),
        ("Mova o cursor até os favoritos.", "move 80 17"),
        ("Por favor leve o mouse para a aba de histórico.", "move 92 40"),
    ):
        assert p.atalho(frase, alvos).splitlines()[0] == comando, frase
    for frase in (
        "Por favor, não clique nas configurações.", "Não clicar nos favoritos",
        "Clica na aba de histórico e depois apaga.", "Clique em preferências ou favoritos.",
        "Clique nos favoritos?", "Por favor, clique em Ajuda.", "Clicar em Excluir",
        "Cole para cima", "Se puder, clique nas configurações.",
    ):
        assert p.atalho(frase, alvos) == "", frase
    alvos[4,6] = dict(tipo="Button",nome="Botão de Configurações")
    assert p.atalho("Clique nas configurações, por favor.", alvos) is None
    print("OK · 7 falas diretas e 10 casos sem atalho ou ambíguos")


async def executar(caso,pasta):
    item = dict(hwnd=123,nome="Favoritos",tipo="Button",rect=[270,130,310,170])
    tela = Tela()
    n = 0
    async def ler(**kw):
        nonlocal n
        n += 1
        if caso=="imagem":
            tela.im = Image.new("RGB",tela.im.size,"black" if n==1 else "green")
        outro = dict(item,rect=[420,200,460,240])
        if caso=="duplicado" or caso=="surgiu" and n>1: return [item,outro]
        if n>1:
            if caso=="mudou": return [outro]
            if caso=="sumiu": return []
            if caso=="renomeado": return [dict(item,nome="Excluir")]
        return [item]
    eventos=[]
    class Simulador(DryRunBackend):
        def post(self,ev):
            eventos.append(ev)
            if ev.kind=="mouse_down":
                tela.im=Image.new("RGB",tela.im.size,"green")
    cfg=s.load_config(None,overrides=dict(s.OVERRIDES,data_dir=pasta,runs_dir=pasta,max_turns=3))
    servico=s.AgentService(cfg)
    async def preparar():
        servico.provider=Controle()
        servico.modelo="simulado"
    servico.carregar_conta=preparar
    d=DisplayGeometry(1,0,0,640,360,1,True)
    with patch.object(s,"DADOS",Path(pasta)), \
         patch.object(s,"make_backend",return_value=tela),patch.object(s,"pick_display",return_value=d), \
         patch.object(s,"cursor_position",return_value=(0,0)),patch.object(p,"Mouse",Simulador), \
         patch.object(p,"janela",return_value=123),patch.object(p,"user",SimpleNamespace(GetForegroundWindow=lambda:123)), \
         patch.object(p.visao_ui,"ler",ler),patch.object(p.visao_ui,"preparar",preparar),patch.object(p,"PAINEL",0), \
         patch.dict(os.environ,{"SKYDIVE_NO_HOOK":"1"}):
        try:
            await servico.start()
            assert servico.initialized,servico.init_error
            assert await servico.start_task("Por favor, clique nos favoritos.", source="voice")
            await asyncio.wait_for(servico.run_task,5)
            res=servico.history[0]
            if caso=="estavel":
                assert res["status"]=="done",res
                assert [e.kind for e in eventos]==["mouse_move","mouse_down","mouse_up"]
                assert all((e.x,e.y)==(290.5,150.5) for e in eventos)
            else:
                assert not eventos and res["status"]=="stopped",res
            print("OK ·",caso,res["status"],len(eventos),"eventos simulados")
        finally:
            await servico.stop()


async def main():
    verificar()
    verificar_falas()
    for caso in ("estavel","duplicado","mudou","renomeado","sumiu","surgiu","imagem"):
        with tempfile.TemporaryDirectory() as pasta:
            await executar(caso,pasta)


if __name__=="__main__":
    asyncio.run(main())

