# Skydive Freefall

Aplicativo nativo para Windows (C# / WPF + WebView2) que deixa um agente de computador — o **Freefall** (Gemini ou ChatGPT via Codex) — sempre à mão numa miniatura flutuante no topo da tela. Fale ou digite o que quer que o PC faça: o agente vê a tela, clica, digita e executa.

[Baixar o instalador](https://github.com/felipinhobxd/SkydiveFreeFall/releases/latest) · [Reportar problema](https://github.com/felipinhobxd/SkydiveFreeFall/issues)

## Baixar e instalar

1. Baixe o `Setup.exe` na página de [releases](https://github.com/felipinhobxd/SkydiveFreeFall/releases/latest).
2. Execute o instalador e marque a opção Whisper para baixar Small e Base (346 MB). O Setup instala o app no seu perfil e, se faltarem, instala também o **.NET Desktop Runtime 8** e o **Microsoft Edge WebView2 Runtime**.
3. Abra **Skydive Freefall** pelo atalho criado. Procure a flor azul no centro do topo da tela.

Requisitos:

- Windows 10 versão 2004 ou mais novo, x64 (testado no Windows 11).
- **Freefall para Windows** instalado em `C:\Program Files\Freefall` (o aplicativo usa o Python e o executor do Freefall; o instalador avisa se não encontrar).
- Para o modo ChatGPT: Codex para Windows conectado à sua conta (veja "Conta e voz").
- Para usar **Gemini**, crie sua chave no [Google AI Studio](https://aistudio.google.com/apikey). Clique com o botão direito na flor, abra **Conta e voz**, selecione **Gemini · Nuvem** em reconhecimento de voz, cole sua chave e salve. O app protege a chave com a DPAPI do seu perfil do Windows. Para trocar, cole outra no mesmo campo. A variável `GEMINI_API_KEY` também funciona.

## Capturas

| | |
| --- | --- |
| ![Barra de digitação](docs/Janela.png) | ![Menu](docs/Menu.png) |
| Barra de digitação | Menu da flor |
| ![Conta e voz](docs/Conta-e-voz.png) | ![Miniatura](docs/Compacto.png) |
| Conta e voz | Miniatura (flor) |

## Como usar a flor

| Ação | Resultado |
| --- | --- |
| Clique esquerdo ou Ctrl+Alt+Espaço | Abre a barra para digitar e coloca o cursor no campo. Enter envia e Shift+Enter quebra a linha. |
| Clique direito | Abre o menu de voz, atividade, histórico, conta, sons e saída. |
| Ctrl+Alt+M | Liga ou desliga a escuta de qualquer janela. No Skydive também funciona Ctrl+M. |
| Clique fora da barra ou Esc | Recolhe a barra ou o menu e conserva o rascunho. |
| Esc duas vezes em até um segundo | Para a tarefa. Sem tarefa ativa, desliga a escuta. |
| Atividade e resultado | Mostra os comandos, as correções e a resposta. Use o X para recolher o painel. |

Os atalhos globais aparecem no menu quando o Windows consegue registrá-los. Se outro programa usa um deles, use os botões. A janela principal é um círculo de 54 × 54 pixels, sempre acima das outras janelas. A barra começa com 422 × 60 e cresce com o texto. Ao enviar um pedido, o app recolhe a barra e tenta devolver o foco ao programa anterior. A área fora do contorno continua disponível para cliques no programa de baixo.

## Corrigir durante uma tarefa

1. Clique com o botão direito na flor e escolha **Ativar microfone**. A escuta começa desligada. As cinco barras verdes indicam que está ligada. Os sons do app ficam suspensos durante a escuta para evitar que o microfone capte os efeitos.
2. Peça, por exemplo, “Escreva uma mensagem para agradecer à equipe. Deixe em rascunho, sem enviar”. Enquanto o agente digita, diga “Corrigindo, escreva só muito obrigado”. Também pode ligar o microfone durante a tarefa com Ctrl+Alt+M.
3. O detector local começa a segurar cliques e teclas após cerca de 90 ms de voz contínua acima do ruído ambiente. Com o Whisper Small, a flor mostra prévias em verde enquanto você fala. As prévias podem mudar até o fim da frase. Só o texto final pode iniciar ou alterar uma tarefa. O agente então revê a tela com o pedido original e as correções. A resposta depende da rede, do modelo e da carga do PC.
4. Para corrigir por escrito, clique na flor, digite a mudança e pressione Enter. Para manter o pedido anterior sem alterações, use o botão de reprodução ou **Continuar tarefa** no menu. Ao concluir, confira **Atividade e resultado**.

Mover o mouse, clicar, rolar ou pressionar uma tecla física pausa o agente. A borda âmbar indica pausa. Se a fala ficar vazia ou a transcrição falhar, a tarefa aguarda outra instrução ou a retomada. O limite padrão da tarefa é de três minutos, incluindo pausas. Para cancelar, use **Parar tarefa** ou Esc duas vezes. **Parar** mantém o microfone ligado se ele já estava ativo. Cada frase posterior pode iniciar outra tarefa. Desligue a escuta quando acabar.

A detecção pode confundir ruído com voz e o reconhecimento pode errar palavras. Uma ação que já foi concluída, como o envio de uma mensagem, pode ser irreversível. Para revisar antes, peça um rascunho e verifique o texto.

## Conta e voz

1. Clique com o botão direito na flor e escolha **Conta e voz**. Se o Codex já está conectado ao ChatGPT, o painel reconhece a conta. Caso contrário, clique em **Conectar ChatGPT** e conclua no navegador. Se o login foi feito pelo próprio Codex, clique em **Atualizar**.
2. Escolha o modelo de controle. O padrão é GPT-6.1 Terra, com esforço baixo, se disponível. Ative Modo Fast apenas se quiser priorizar a resposta do modelo e gastar mais da cota do plano. Esse modo não altera a velocidade de captura local. A lista vem da conta. A mesma chave serve para controle e voz pelo Gemini.
3. Selecione a voz e salve. Para trocar, termine a tarefa e desligue o microfone primeiro.
   - **ChatGPT** usa um modelo com entrada de áudio disponível no Codex, como o GPT-6.3 Astra. O aplicativo envia cada frase depois de uma pausa. A fala e o controle usam os limites do plano. Não é a sessão de voz contínua do Skydive oficial.
   - **Whisper Small** prioriza a precisão em português. **Whisper Base** usa menos CPU e pode transcrever mais rápido. Ambos rodam no próprio PC com ajuste automático para voz baixa. O áudio fica local. O texto reconhecido segue para o agente. A pasta bridge\whisper inclui as licenças e a origem dos componentes.
   - **Gemini** envia a fala ao Google, se configurado e selecionado.

O login é gerenciado pelo Codex. O painel não pede senha, chave de API da OpenAI ou cópia de credenciais. Trocar a conta no Codex afeta também outros clientes que usam o mesmo login. O botão Atualizar consulta de novo o catálogo e as preferências salvas.

## IA local (Ollama)

Além dos modos de conta, o servidor aceita o modelo local **IA local · Ollama**, que usa o executável `ollama.exe` do Ollama (instalado em `%LOCALAPPDATA%\Programs\Ollama`). Se o servidor Ollama já estiver rodando, a opção já aparece; caso contrário, o app inicia o servidor com o diretório de modelos do usuário (padrão `D:\OllamaModels`), sem interromper um servidor já em execução. O modelo padrão é `qwen3.5:4b`. Pode ser alterado pela opção no menu **Conta e voz** ou pela variável de ambiente `SKYDIVE_OLLAMA_MODEL`.

O hardware desta máquina (CPU de desktop, ~4 GB de VRAM livre, ~16 GB de RAM) não consegue reproduzir o GPT-6.1 Terra: modelos pequenos (2B–4B) respondem, mas perdem a precisão em cliques de botões/abas, cliques por coordenadas e etapas de desenho. Use a IA local como alternativa rápida quando o modelo de conta falhar ou demora; ela não substitui o modelo da conta.

Quando o Gemini está selecionado, as regras de coordenadas do Windows (`REGRAS_WINDOWS`) são adicionadas ao prompt do Gemini e o servidor troca para o modelo de reserva (`gemini-3.1-flash-lite`) se o modelo principal falhar antes do primeiro chunk, com limite de tempo por tentativa de 8 s e 16 s para o primeiro token. Todos os provedores também recebem `REGRAS_EFICIENTE` (responda apenas com os comandos necessários, no menor número possível).

A pausa por mouse/telas/parâmetros físicos também foi endurecida: apenas o tremor de mouse logo após iniciar ou retomar a tarefa é ignorado, e o app espera a janela do painel receber o foco (com retentativas) antes de continuar.

## Reconhecimento ao vivo

No menu **Conta e voz**, escolha **Whisper Small**. Ao ligar o microfone, o aplicativo prepara uma cópia do modelo na placa de vídeo via Vulkan para o texto definitivo e outra na CPU em baixa prioridade para as legendas. Isso usa mais memória e pode levar alguns segundos na primeira ativação. A escuta já funciona pela CPU durante essa preparação. Desligar o microfone libera os dois processos.

O contorno verde reage ao volume de entrada. Uma legenda com reticências é provisória. Se a barra estiver aberta, a prévia aparece no campo vazio sem substituir o rascunho digitado. O botão X fecha a legenda sem desligar a escuta. O áudio e as prévias ficam no computador. O processamento do pedido final pelo agente continua sujeito à cota do plano.

O Silero verifica se há fala antes da transcrição pelos novos motores. O reconhecimento pode começar após 60 ms de silêncio. Caso você continue falando, o resultado provisório é descartado. Para preservar correções no meio da frase, a confirmação aguarda pelo menos 500 ms de pausa, ou 750 ms depois de falas muito curtas. Uma ordem de parada isolada reconhecida pode encurtar a espera para 330 ms. A transcrição também precisa estar pronta. Use Esc duas vezes para parar pelo teclado.

Em caso de falha do Vulkan, o app mantém o caminho anterior pela CPU. Para forçar esse caminho desde a abertura, defina SKYDIVE_VOZ_GPU=0. Para economizar CPU e memória mantendo a aceleração do texto final, use SKYDIVE_PREVIAS=0. Defina as variáveis antes de abrir o aplicativo. A origem e as licenças ficam em bridge/whisper, inclusive nas subpastas vulkan e silero.

## Tela e mouse

Abra a janela que deseja controlar e depois use o painel. Ao iniciar, o painel tenta devolver o foco à janela que estava em uso. O aplicativo usa a tela selecionada no Freefall. Na aba Atividade, a linha de leitura mostra a resolução, o número de controles reconhecidos e a duração da consulta local mais recente. A latência do modelo aparece separadamente.

- Durante a tarefa, o aplicativo usa captura DXGI com alvo de 24 leituras/s, até 1920 pixels no lado maior. Se a GPU ou o monitor não permitir, usa MSS. Para forçar esse modo, defina SKYDIVE_GPU=0 antes de iniciar. Em repouso, a captura fica pausada.
- Os ícones e os botões expostos pelo Windows UI Automation ganham coordenadas na mesma imagem que o Terra vê. Em jogos, páginas com canvas ou programas sem controles acessíveis, o modelo depende da imagem.
- Com o ChatGPT selecionado, um comando literal como “Mova o mouse até o botão Configurações” pode ser resolvido localmente. Para clicar diretamente use, por exemplo, “Clique no ícone Favoritos”. O atalho de clique aceita um botão ou aba inequívoca de navegação como Favoritos, Configurações, Preferências, Histórico, Pesquisar, Pesquisa, Buscar, Ajuda, Início, Exibir ou Visualizar. Tarefas que exigem interpretação usam o modelo. Se dois controles têm o mesmo nome, indique a seção ou a posição.
- Antes de clicar, o aplicativo compara a região com outra captura e confere o controle identificado. Uma mudança pode interromper a ação ou levar a nova análise. Nenhum detector garante acerto em toda interface.
- Enquanto o agente trabalha, o painel pede ao Windows para excluí-lo de capturas, inclusive em programas de gravação compatíveis. Ele pode mudar de canto para liberar um alvo e volta ao final.

## Dados e execução

O aplicativo usa o executor Freefall instalado no computador e pode clicar e digitar. O servidor captura durante as tarefas e mantém os últimos quadros em memória. Quando uma tarefa requer o modelo, ele recebe uma imagem por turno e o comando. No ChatGPT, recebe também os nomes e centros de controles visíveis da janela ativa. A leitura de acessibilidade exclui senhas, textos de documentos e valores de campos, mas a imagem da tela pode conter essas informações. Evite telas sensíveis. A escolha de voz e a escolha de controle são independentes.

A interface local usa WebView2. A janela abre sua própria versão do servidor em bridge\servidor.py com o Python do Freefall. O socket /ws exige a chave temporária enviada por um pipe privado e aceita a origem local da interface. O serviço escolhe a porta 8765 ou uma porta local livre se houver outro servidor. O fechamento da janela encerra o serviço que ela abriu. Os arquivos originais em C:\Users\Admin\FreefallSkydive continuam independentes.

As preferências, o perfil WebView2 com histórico, os logs e a telemetria local ficam em %LOCALAPPDATA%\SkydiveFreefall. O registro interno de tarefas desta versão fica em tarefas.sqlite nessa mesma pasta. O banco antigo do Freefall continua intacto. O histórico exibido na interface permanece no perfil do WebView. O modo WAL com sincronização normal reduz esperas de escrita, mas os últimos registros podem se perder se o PC ficar sem energia. Em caso de falha, consulte logs\server.log nessa pasta do aplicativo e confira se o Codex para Windows está atualizado.

## Compilar

Requisitos de desenvolvimento: SDK .NET 8, PowerShell, Freefall instalado (`C:\Program Files\Freefall\brain\python\python.exe` com as dependências do Freefall) e Inno Setup 6.4+ (somente para gerar o instalador).

No PowerShell, na pasta do projeto:

```powershell
# 1. Componentes grandes de voz (Whisper, Silero e Vulkan; ~430 MB, com SHA-256 conferido)
powershell -ExecutionPolicy Bypass -File .\BaixarVoz.ps1

# 2. Compila o aplicativo (o script usa ..\..\work\sdk\dotnet.exe se existir, senao o dotnet do PATH)
.\Compilar.ps1
# ou: dotnet build SkydiveFreefall.csproj -c Release

# 3. Gera o instalador
powershell -ExecutionPolicy Bypass -File .\instalador\BaixarPrereqs.ps1
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" .\instalador\SkydiveFreefall.iss
# resultado: dist\Setup.exe
```

Os componentes de voz não ficam no Git (o modelo `ggml-small-q8_0.bin` tem 264 MB, acima do limite de 100 MB por arquivo do GitHub); o `BaixarVoz.ps1` baixa exatamente os mesmos arquivos com os hashes registrados em `bridge/whisper/ORIGEM.md`. O Setup inclui os motores e oferece o download dos dois modelos com verificação SHA-256. Sem esses componentes o aplicativo abre, mas o reconhecimento de voz local fica indisponível.

Requisitos verificados nesta máquina incluem .NET Desktop Runtime 8 x64, WebView2 Runtime, Freefall com Python 3.13 em C:\Program Files\Freefall\brain\python e Codex assinado pela OpenAI em %LOCALAPPDATA%\OpenAI\Codex\bin. A integração usa o protocolo experimental do Codex App Server. Mudanças do Codex ou do catálogo podem exigir atualização.

A compilação descompacta gpu.zip na pasta gpu, sem baixar componentes. O pacote traz DXcam 0.3.0, comtypes 1.5.1 e NumPy 2.5.5 para CPython 3.13 x64, obtidos do PyPI. As licenças acompanham os pacotes nos respectivos diretórios .dist-info/licenses.

### Testes locais

Sem usar a conta ou mover o ponteiro, a partir da pasta do projeto no PowerShell:

```powershell
& "C:\Program Files\Freefall\brain\python\python.exe" -B -X utf8 testes\precisao_local.py
& "C:\Program Files\Freefall\brain\python\python.exe" -B -X utf8 testes\correcoes.py

& "C:\Program Files\Freefall\brain\python\python.exe" -B -X utf8 testes\voz_lote.py
& "C:\Program Files\Freefall\brain\python\python.exe" -B -X utf8 testes\voz_tempo_real.py
```

## Estrutura do repositório

| Caminho | O que é |
| --- | --- |
| `Painel.cs` | Janela WPF do painel: cria o WebView2, sobe o `bridge\servidor.py` com chave de sessão por pipe privado e serve a UI. |
| `Miniatura.cs` | Geometria da miniatura (flor, barra, menu, painel, ajustes), atalhos globais e região arredondada da janela. |
| `VisaoUI.cs` | Modo `--uia`: lê botões e controles acessíveis da janela ativa pelo UI Automation. |
| `Registro.cs` | Grava falhas do painel nativo em `%LOCALAPPDATA%\SkydiveFreefall\logs\app.log`. |
| `static\` | Interface (HTML/CSS/JS) carregada no WebView2, com os estilos `desktop.css` e `flutuante.css`. |
| `bridge\servidor.py` | Servidor local (Starlette/uvicorn) do agente, WebSocket autenticado, captura, voz e integração com o Freefall. |
| `bridge\plano.py` | Conta ChatGPT/Codex e catálogo de modelos. |
| `bridge\voz.py`, `bridge\motor.py` | Reconhecimento local com whisper.cpp (CPU e Vulkan) e detecção de fala Silero. |
| `bridge\precisao.py`, `bridge\captura.py`, `bridge\interrupcao.py`, `bridge\visao_ui.py` | Cliques precisos, captura DXGI/MSS, escuta/interrupção e leitura de controles. |
| `bridge\whisper\` | Manifests de origem e licenças dos componentes de voz (os binários grandes vêm do `BaixarVoz.ps1` ou do instalador). |
| `gpu.zip` | Wheels Python (DXcam, comtypes, NumPy) descompactados na compilação. |
| `instalador\` | Script do Inno Setup (`SkydiveFreefall.iss`) e `BaixarPrereqs.ps1` (.NET 8 e WebView2). |
| `testes\` | Testes locais de precisão, correções por voz e desempenho do Whisper. |
| `docs\` | Capturas de tela usadas neste README. |

## Licença

O código deste repositório está sob a licença MIT (veja [LICENSE](LICENSE)). Os componentes de terceiros incluídos no instalador (whisper.cpp, Whisper.net Runtime Vulkan, Silero VAD, modelos Whisper da OpenAI, DXcam, comtypes, NumPy e WebView2) mantêm as próprias licenças, listadas em `bridge\whisper\` e dentro de `gpu.zip`.
