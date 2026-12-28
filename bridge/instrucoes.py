"""Regras extras de controle de tela para modelos que nao usam o prompt do Codex.

O Freefall entrega um prompt generico em grade 0-1000. Modelos pequenos
(Gemini Flash Lite e modelos locais) erram com facilidade em telas reais cheias
de controles parecidos. Estas regras sao anexadas ao prompt do sistema apenas
para esses provedores; o prompt original do Freefall nao e alterado.
"""

REGRAS_WINDOWS = """
Regras adicionais para controlar um PC Windows real (valem em todos os turnos):
- Coordenadas: use a grade 0-1000 da captura anexada (0 0 = canto superior esquerdo, 1000 1000 = canto inferior direito). Nunca use pixels da imagem.
- Clique normal e sempre com o botao esquerdo: escreva click X Y ou click X Y left. Nunca use right ou middle sem o usuario pedir clique direito ou central.
- Clique no centro do alvo. Antes de agir, identifique pelo texto ou pelo icone o que e o alvo e a qual janela, painel ou dialogo ele pertence.
- Quando houver controles parecidos (por exemplo, dois X de fechar, um na barra da janela e outro dentro de um painel), escolha o que pertence especificamente ao painel, janela, dialogo ou elemento citado pelo usuario. Nao pegue o X mais alto da tela por engano.
- Trabalhe no aplicativo que ja esta na tela; so abra outro aplicativo ou use atalhos globais se o pedido exigir.
- Para digitar em um campo, clique primeiro no campo (ou confirme que o cursor ja esta nele) e so depois use type. Para salvar, clique no botao Salvar visivel; nunca digite o nome do botao no lugar de clicar nele.
- Responda em portugues do Brasil apenas em say e done; os comandos ficam em ingles.
- So escreva done quando a captura de tela mostrar que o resultado pedido ja esta visivel. Se o seu turno apenas enviou comandos que vao mudar a tela, pare sem done e aguarde a proxima captura. Nunca invente sucesso.
- Se o seu ultimo comando nao mudou a tela, nao repita o mesmo comando: olhe a nova captura e escolha outro alvo ou outro caminho.
- Para desenhar formas, use drag (ou hold mouse left, move e release mouse) para tracar cada traco; cliques isolados nao desenham linhas. Depois de desenhar, confira a proxima captura antes de clicar em Salvar e antes de done.
""".strip()

REGRAS_EFICIENTE = """
Regras de eficiencia (valem em todos os provedores):
- Responda apenas com os comandos necessarios, no menor numero de linhas possivel.
- No maximo 2 comandos por turno, a menos que a tarefa exija mais.
- Nunca escreva explicacao, comentario, numeracao ou texto fora dos comandos.
- Cada comando deve ser o minimo necessario; nao repita comandos ja enviados.
- Prefira atalhos quando existirem.
- Pare cedo (apos os comandos necessarios) e aguarde a nova captura, a menos que a tarefa exija mais.
""".strip()
