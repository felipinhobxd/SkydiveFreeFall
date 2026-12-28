# Reconhecimento de voz local

Este diretório contém o [whisper.cpp para Windows x64](https://github.com/ggml-org/whisper.cpp/releases/tag/b5907), versão 1.9.6, compilação b5907, e o [Whisper Base multilíngue da OpenAI](https://github.com/openai/whisper) convertido para GGML Q8 pelo projeto whisper.cpp. A CLI usa a CPU. O modo Small também inclui um [motor Vulkan](vulkan/ORIGEM.md) e o [detector Silero](silero/ORIGEM.md). O reconhecimento local dispensa conexão com a internet.

| Arquivo original | SHA-256 conferido no empacotamento |
| --- | --- |
| [whisper-bin-x64.zip](https://github.com/ggml-org/whisper.cpp/releases/download/b5907/whisper-bin-x64.zip) | ecca07b277d943e9b9f4712856a144b857271a6b333104e511e1988e80db582b |
| [ggml-base-q8_0.bin](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-base-q8_0.bin) | c577b9a86e7e048a0b7eada054f4dd79a56bbfa911fbdacf900ac5b567cbb7d9 |

Do ZIP, foram incluídos apenas whisper-cli.exe, whisper.dll e as bibliotecas ggml*.dll de Release. Mantenha o modelo e os arquivos de licença na mesma pasta. As licenças MIT dos componentes estão em LICENSE-OpenAI.txt, LICENSE-whisper.cpp.txt e LICENSE-ggml.txt.

O módulo voz.py envia o áudio ao reconhecedor pela entrada padrão e recebe o texto pela saída padrão. O texto reconhecido segue para o agente selecionado na interface, que pode processá-lo online. Confira o texto reconhecido em situações de ruído ou para nomes próprios.

O modo de maior precisão usa o [Whisper Small multilíngue Q8](https://huggingface.co/ggerganov/whisper.cpp/blob/main/ggml-small-q8_0.bin). O arquivo ggml-small-q8_0.bin tem 264.464.607 bytes e SHA-256 conferido 49c8fb02b65e6049d5fa6c04f81f53b867b5ec9540406812c643f177317f779f. A licença OpenAI acima também cobre este modelo.

