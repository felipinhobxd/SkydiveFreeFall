"""Testes de legendas, interrupção e ruído sem microfone nem conta."""
import asyncio
import random
import sys
import unittest
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bridge"))
from interrupcao import Escuta
import voz
import motor

FALA = b"\0\x10" * 480
PAUSA = bytes(960)


class Simulador:
    name = "whisper:simulado"
    rascunho = True

    def __init__(self):
        self.msgs = []
        self.finais = []
        self.completo = False

    def iniciar_fala(self):
        return self

    def emit(self, msg):
        if msg.get("partial"):
            self.msgs.append(msg["text"])

    def eh_parada(self, texto):
        return texto == "Pare."

    async def parcial(self, pcm, taxa):
        return "Clique"

    async def transcribe(self, pcm, taxa):
        return "Não clique nesse botão." if self.completo else "Não."

    async def concluir_fala(self, alvo, texto):
        self.finais.append(texto)


class Legendas(unittest.IsolatedAsyncioTestCase):
    def test_eco_do_vocabulario(self):
        self.assertTrue(motor.eco("Não, aba, ícone, pasta, arquivo, janela.", voz.VOCABULARIO))
        self.assertFalse(motor.eco("Não clique no ícone da pasta.", voz.VOCABULARIO))

    async def _testar(self, cancelar):
        s = Simulador()
        escuta = Escuta(s, s, True)

        async def audio():
            for bloco in [FALA]*21 + [PAUSA]*12:
                yield bloco, 16000
                await asyncio.sleep(0)
            self.assertIn("Clique", s.msgs)
            self.assertFalse(s.finais)
            if cancelar:
                escuta.descartar()
            s.completo = True
            for bloco in [FALA]*27 + [PAUSA]*23:
                yield bloco, 16000
                await asyncio.sleep(0)

        await escuta.run(audio())
        self.assertEqual(s.msgs[-1], "")
        self.assertEqual(s.finais, [] if cancelar else ["Não clique nesse botão."])

    async def test_pausa_no_meio(self):
        await self._testar(False)

    async def test_cancelar_com_previa(self):
        await self._testar(True)

    async def test_ruido_e_encerramento(self):
        motor = voz.Acelerador(voz.MODELOS["small"][0], previa=True)
        motor.ligar()
        try:
            await motor.inicio
            self.assertTrue(motor.pronto())
            gerador = random.Random(23)
            ruido = array("h", (gerador.randint(-2500,2500) for _ in range(16000)))
            self.assertEqual(await motor.reconhecer(ruido.tobytes()), "")
            self.assertEqual(await motor.reconhecer(bytes(16000)), "")
        finally:
            await motor.fechar()
        self.assertFalse(motor.pronto())


if __name__ == "__main__":
    unittest.main(verbosity=2)

