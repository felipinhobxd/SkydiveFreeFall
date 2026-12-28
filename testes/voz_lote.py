"""Verifica o processamento de voz e o lote de ações sem usar o PC ou a conta."""
import asyncio
import sys
from array import array
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"bridge"))
import plano, voz


class Cliente:
    async def reply(self, *args):
        pass


async def verificar():
    assert voz.disponivel("small") and voz.disponivel("whisper")
    assert voz.limpar("Bom dia, pessoal. Bom dia, pessoal.") == "Bom dia, pessoal."
    assert voz.limpar("Não. Não clique.") == "Não. Não clique."
    assert voz.ajustar_volume(bytes(480)) == bytes(480)
    alto = array("h", [-30000, 32000]).tobytes()
    assert voz.ajustar_volume(alto) == alto
    baixo = array("h", [-1400,1400]).tobytes()
    assert max(array("h",voz.ajustar_volume(baixo))) == 12000
    print("OK · instalação, repetição, silêncio e ganho")
    linhas = ["move 12 34", 'done "Pronto"']
    terminou = asyncio.Event()

    async def resposta(self, mensagens, **kw):
        self.lote = plano.Lote(Cliente())
        await self.lote.reply({"method":"item/tool/call", "params":{
            "tool":plano.cli.TOOL_NAME,"arguments":{"lines":linhas}}},{"success":True})
        try:
            for linha in linhas:
                yield linha
            raise AssertionError("Não aguardar o encerramento remoto depois do lote")
        finally:
            terminou.set()

    with patch.object(plano.cli.ChatGPTProvider,"stream",resposta):
        gpt = plano.WindowsGPT("teste")
        assert [l async for l in gpt.stream([])] == linhas
        assert terminou.is_set()
    print("OK · lote completo e fechamento imediato do turno")


if __name__ == "__main__":
    asyncio.run(verificar())
