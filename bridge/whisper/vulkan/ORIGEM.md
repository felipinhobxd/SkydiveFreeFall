# Motor local do Whisper para Windows x64

As cinco bibliotecas nativas vieram de `build/win-x64` no pacote [Whisper.net.Runtime.Vulkan 1.9.6](https://www.nuget.org/packages/Whisper.net.Runtime.Vulkan/1.9.6). O motor usa os modelos GGML da pasta superior e o driver Vulkan já instalado no Windows. O subprocesso recebe áudio pela entrada padrão e devolve o texto pela saída padrão.

## Integridade e compatibilidade

A assinatura do repositório NuGet.org foi verificada com `dotnet nuget verify --all` antes da extração. O certificado de repositório da Microsoft tinha impressão SHA-256 `1f4b311d9acc115c8dc8018b5a49e00fce6da8e2855f9f014ca6f34570bc482d`.

| Arquivo | SHA-256 |
| --- | --- |
| [whisper.net.runtime.vulkan.1.9.6.nupkg](https://api.nuget.org/v3-flatcontainer/whisper.net.runtime.vulkan/1.9.6/whisper.net.runtime.vulkan.1.9.6.nupkg) | `d2fcb589269d1a70ae164f1402adba977aad3504579dfb50fe993674527be11e` |
| ggml-base-whisper.dll | `c93203d665cc1dff6d8a30887780f714dbad488dff35e77bb69d7580c6507bc3` |
| ggml-cpu-whisper.dll | `06fc010ea462f92024dc15e60d83566be7b9349033009d26e0b5764934df25b6` |
| ggml-vulkan-whisper.dll | `c580e2310b6bd5b5e76b07830abf2347014cda6008f6d51ee74ca20119955239` |
| ggml-whisper.dll | `33ba7c112cc450dcc8a10678bc155f8acc8988938522c43986ef27f20fdad34e` |
| whisper.dll | `8292f1e4134e2983d341d3d4a5cc666807793bc8e1136eee0756ffd23ac54006` |

`motor.py` confere os hashes antes de carregar a biblioteca. Para atualizar a versão, confira as estruturas C de `whisper_context_params` e `whisper_full_params` usadas pelo módulo ctypes. No [código do Whisper.net 1.9.6](https://github.com/sandrohanea/whisper.net/tree/eb7fdccbe5cfd3ad2102f7360aed8621c0ea4902), o submódulo aponta para [whisper.cpp 96ec4d9](https://github.com/ggml-org/whisper.cpp/blob/96ec4d9823e9d0211944172da35f9f29134af990/include/whisper.h). A soma SHA-256 do cabeçalho é `a7d19f7feb5be52426628ff07e0602de28a30dc4312d0d0603e1e536753f76dd`. Os tamanhos usados no Windows x64 são de 48 e 304 bytes, respectivamente.

## Licenças

Whisper.net é distribuído sob a licença MIT em [LICENSE-Whisper.net.txt](LICENSE-Whisper.net.txt). As licenças MIT de [whisper.cpp](../LICENSE-whisper.cpp.txt), [GGML](../LICENSE-ggml.txt) e [OpenAI Whisper](../LICENSE-OpenAI.txt) acompanham o reconhecedor na pasta superior. O arquivo LICENSE do commit 96ec4d9 é idêntico ao de whisper.cpp incluído nessa pasta.
