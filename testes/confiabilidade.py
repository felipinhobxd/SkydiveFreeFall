"""Provas das camadas de confiabilidade: regras extras de tela,
troca de modelo antes do primeiro chunk, grace de mouse e suporte da IA local."""

import asyncio
import os
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge"))
sys.path.insert(0, "C:/Program Files/Freefall/brain/python/Lib/site-packages")

import servidor as s
import ia_local
import provedores
from interrupcao import Direcao
from instrucoes import REGRAS_EFICIENTE, REGRAS_WINDOWS
from freefall.providers.base import ProviderError
from freefall.types import Message


# ---------------------------------------------------------------- provedores

class ProvedorFake:
    def __init__(self, nome, space="norm1000", modo="ok", texto="click 1 2 left"):
        self.name = nome
        self.coordinate_space = space
        self.modo = modo
        self.texto = texto
        self.kwargs = None
        self.mensagens_veis = None

    def stream(self, mensagens, **kwargs):
        self.kwargs = kwargs
        self.mensagens_veis = mensagens
        return self._gerar()

    async def _gerar(self):
        if self.modo == "ok":
            yield self.texto
        elif self.modo == "timeout":
            await asyncio.sleep(30)
        elif self.modo == "semresposta":
            return
        else:
            raise ProviderError(f"HTTP 503 from {self.name}", status=503)


class ProvedorDeriva(ProvedorFake):
    """Entrega um primeiro chunk e depois falha: não pode trocar de modelo."""

    def stream(self, mensagens, **kwargs):
        async def gen():
            yield "primeiro"
            raise ProviderError("boom", status=500)
        return gen()


class ProvasComRegras(unittest.IsolatedAsyncioTestCase):

    async def test_anexa_regras_uma_vez(self):
        p = ProvedorFake("m1")
        w = provedores.ComRegras(p)
        msgs_in = [Message("system", "prompt"), Message("user", "ctx")]
        chunks = []
        async for c in w.stream(msgs_in, images=[], max_tokens=600):
            chunks.append(c)
        self.assertEqual(chunks, ["click 1 2 left"])
        self.assertIn(REGRAS_EFICIENTE, p.mensagens_veis[0].content)
        self.assertIn(REGRAS_WINDOWS, p.mensagens_veis[0].content)
        # A lista original nao e mutada.
        self.assertNotIn(REGRAS_WINDOWS, msgs_in[0].content)
        async for c in w.stream(msgs_in, images=[], max_tokens=600):
            pass
        self.assertEqual(p.mensagens_veis[0].content.count(REGRAS_WINDOWS), 1)
        self.assertEqual(p.mensagens_veis[0].content.count(REGRAS_EFICIENTE), 1)

    async def test_regras_nao_anexadas_sem_norm1000(self):
        p = ProvedorFake("m1", space="pixels")
        w = provedores.ComRegras(p)
        async for c in w.stream([Message("system", "prompt")]):
            pass
        self.assertIn(REGRAS_EFICIENTE, p.mensagens_veis[0].content)
        self.assertNotIn(REGRAS_WINDOWS, p.mensagens_veis[0].content)

    async def test_regras_nao_anexadas_sem_system(self):
        p = ProvedorFake("m1")
        w = provedores.ComRegras(p)
        async for c in w.stream([Message("user", "ctx")]):
            pass
        self.assertEqual(p.mensagens_veis[0].content, "ctx")


class ProvasComFallback(unittest.IsolatedAsyncioTestCase):

    async def coletar(self, cadeia, mensagens=None):
        itens = []
        async for c in cadeia.stream(mensagens or [Message("user", "x")]):
            itens.append(c)
        return itens

    async def test_troca_antes_do_primeiro_chunk(self):
        ruim = ProvedorFake("bad", modo="erro")
        bom = ProvedorFake("bom", texto="segundo ok")
        cadeia = provedores.ComFallback([ruim, bom], timeout_s=0.2)
        itens = await self.coletar(cadeia)
        self.assertEqual(itens, ["segundo ok"])

    async def test_timeout_antes_do_primeiro_chunk(self):
        lenta = ProvedorFake("lenta", modo="timeout")
        bom = ProvedorFake("bom", texto="ok")
        cadeia = provedores.ComFallback([lenta, bom], timeout_s=0.2)
        itens = await self.coletar(cadeia)
        self.assertEqual(itens, ["ok"])

    async def test_erro_fora_sem_reserva_propaga(self):
        ruim = ProvedorFake("bad", modo="erro")
        cadeia = provedores.ComFallback([ruim], timeout_s=0.2)
        with self.assertRaises(ProviderError):
            await self.coletar(cadeia)

    async def test_nao_troca_apos_primeiro_chunk(self):
        d = ProvedorDeriva("d")
        bom = ProvedorFake("bom")
        cadeia = provedores.ComFallback([d, bom], timeout_s=0.2)
        it = cadeia.stream([Message("user", "x")])
        itens = []
        with self.assertRaises(ProviderError):
            async for c in it:
                itens.append(c)
        self.assertEqual(itens, ["primeiro"])

    async def test_proxima_vez_tem_prioridade_do_reserva(self):
        ruim = ProvedorFake("bad", modo="erro")
        bom = ProvedorFake("bom", texto="reserva")
        cadeia = provedores.ComFallback([ruim, bom], timeout_s=0.2)
        await self.coletar(cadeia)
        self.assertEqual(cadeia._ordem(), [1, 0])

    def test_cadeia_modelos(self):
        self.assertEqual(
            provedores.cadeia_modelos("a", ["b", "a", "", " c"]),
            ["a", "b", "c"],
        )


class TestProvedorGemini(unittest.IsolatedAsyncioTestCase):

    async def test_cria_cadeia_e_anexa_regras(self):
        criados = []

        def fake_get_provider(spec, cfg):
            p = ProvedorFake(spec.replace("gemini:", "", 1))
            criados.append((spec, p))
            return p

        with patch.object(provedores, "get_provider", fake_get_provider):
            w = provedores.provedor_gemini(
                None, ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"], timeout_s=0.2
            )
            async for c in w.stream([Message("system", "p"), Message("user", "u")]):
                pass

        self.assertEqual(
            [spec for spec, _ in criados],
            ["gemini:gemini-3.5-flash-lite", "gemini:gemini-3.1-flash-lite"],
        )
        for _, p in criados:
            self.assertEqual(p.coordinate_space, "norm1000")
        # O wrapper anexa as regras ao system message.
        self.assertIn(REGRAS_WINDOWS, criados[0][1].mensagens_veis[0].content)


# ---------------------------------------------------------------- ia_local

class TestIaLocal(unittest.TestCase):

    def test_tem_modelo(self):
        self.assertTrue(ia_local.tem_modelo(["qwen3.5:4b"], "qwen3.5:4b"))
        self.assertTrue(ia_local.tem_modelo(["qwen3.5:4b"], "qwen3.5"))
        self.assertFalse(ia_local.tem_modelo(["other:1"], "qwen3.5:4b"))

    def test_modelo_padrao_do_global(self):
        with patch.object(ia_local, "MODELO_PADRAO", "x:1"):
            self.assertEqual(ia_local.modelo_padrao(), "x:1")

    def test_diretorio_modelos_prefere_diretorio_valido(self):
        with patch.dict(os.environ, {"OLLAMA_MODELS": r"D:\OllamaModels"}):
            self.assertEqual(str(ia_local.diretorio_modelos()), r"D:\OllamaModels")

    def test_garantir_servidor_quando_ja_responde(self):
        with patch.object(ia_local, "listar_modelos", lambda timeout=0.45: ["qwen3.5:4b"]):
            self.assertTrue(ia_local.garantir_servidor())

    def test_garantir_servidor_sem_exe(self):
        with patch.object(ia_local, "listar_modelos", lambda timeout=0.45: None), \
             patch.object(ia_local, "caminho_exe", lambda: None):
            self.assertFalse(ia_local.garantir_servidor(timeout_s=0.2))


# ---------------------------------------------------------------- servidor

class UsuarioFake:
    def __init__(self, painel, n, alvo):
        self.painel = painel
        self.n = n
        self.alvo = alvo
        self.chamadas = 0

    def GetForegroundWindow(self):
        self.chamadas += 1
        if self.chamadas <= self.n:
            return self.painel
        return self.alvo


def novo_servico():
    return s.AgentService(s.load_config(None, overrides=s.OVERRIDES))


class TestEntrada(unittest.TestCase):

    def setUp(self):
        self.a = novo_servico()

    def test_mouse_move_fora_do_grace(self):
        d = Direcao(1)
        d.graca_ate = time.monotonic() + 5
        self.a.direcao = d
        self.a._entrada_real("mouse_move", None, 0)
        self.assertFalse(d.bloqueio.is_set())
        d.graca_ate = 0.0
        self.a._entrada_real("mouse_move", None, 0)
        self.assertTrue(d.bloqueio.is_set())
        # Um clique continua pausando na hora, mesmo dentro do grace.
        d.bloqueio.clear()
        d.graca_ate = time.monotonic() + 5
        self.a._entrada_real("mouse_down", None, 0)
        self.assertTrue(d.bloqueio.is_set())


class TestFoco(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        self.a = novo_servico()
        self.a.capturer = SimpleNamespace(
            atualizar=self._atualizar_stub, pausar=lambda: None)

    async def _atualizar_stub(self, **kw):
        pass

    async def test_confirmar_foco_espera_proximo_plano(self):
        usuario = UsuarioFake(100, 2, 555)
        with patch.object(s.precisao, "PAINEL", 100), \
             patch.object(s.precisao, "user", usuario), \
             patch.object(s, "FOCUS_WAIT_S", 1.0):
            self.a.painel_pronto.set()
            ok = await asyncio.wait_for(self.a._confirmar_foco(), 2)
        self.assertTrue(ok)

    async def test_confirmar_foco_pode_falhar(self):
        usuario = UsuarioFake(100, 999, 555)
        with patch.object(s.precisao, "PAINEL", 100), \
             patch.object(s.precisao, "user", usuario), \
             patch.object(s, "FOCUS_WAIT_S", 0.2):
            self.a.painel_pronto.set()
            ok = await asyncio.wait_for(self.a._confirmar_foco(), 2)
        self.assertFalse(ok)

    async def test_confirmar_foco_nao_erro_se_painel_nunca_confirma(self):
        usuario = UsuarioFake(100, 999, 555)
        with patch.object(s.precisao, "PAINEL", 100), \
             patch.object(s.precisao, "user", usuario), \
             patch.object(s, "FOCUS_WAIT_S", 0.1):
            ok = await asyncio.wait_for(self.a._confirmar_foco(), 5)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main(verbosity=2)
