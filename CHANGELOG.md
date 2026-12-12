# Novidades do Nomad

Cada versão publicada tem aqui a sua seção `## X.Y`. O GitHub Actions copia a seção para a página da Release.

## 7.6

- **Janela de chat** (tema escuro): abre com `iniciar_nomad.bat --janela`. Botões conforme a pergunta, botão Parar, barra de progresso de verdade e aviso amarelo quando o Nomad espera você. Confirmações fortes continuam digitadas.
- A resposta da IA aparece enquanto ela escreve, linha por linha (no terminal e na janela). O Parar deixa na tela o que já foi escrito. O raciocínio e as ações da IA nunca aparecem por esse caminho: a ação continua passando pelo porteiro.
- A IA responde direto, sem a etapa longa de raciocínio (pedido ao motor com `enable_thinking: false`). Se o motor não aceitar esse pedido, o Nomad segue sem ele.
- A barra de cima mostra só a edição, se a versão é OFICIAL ou NÃO OFICIAL, o idioma e a versão.
- O nome do modelo de IA aparece só no `/modelo` (saiu do `/status` e das mensagens).
- O Nomad tem um campo de nome ao lado da versão. A tela de abertura do chat mostra "Nomad 7.6 · OFICIAL" (ou NÃO OFICIAL). Quem decide "oficial" é a assinatura, nunca o nome.
- Ctrl+C durante um comando interrompe só aquele comando, sem fechar o Nomad.

## 7.5

- A assinatura oficial agora existe **só no GitHub**. Uma chave nova e aleatória fica guardada como segredo do repositório e só é usada pelo GitHub Actions, depois da aprovação do autor. Nenhum PC consegue mais criar uma versão oficial.
- A fonte oficial de atualizações passa a ser o **GitHub Releases** (`brunovrl08/nomad`). O Google Drive deixa de ser usado.
- Saiu o `/empacotar`. O `/assinar_manifesto` (só na distribuição de desenvolvedor) gera um manifesto sem assinatura, para testes.
- **Não existe mais senha.** O nomad-D só existe na distribuição de desenvolvedor, e nada nele cria uma versão oficial.
- Versões não oficiais podem vir de um arquivo do PC ou de um link do GitHub de outra pessoa.
- Testes automáticos num Windows de verdade a cada envio de código.
- Correção: aberto a partir de um terminal PowerShell 7, o Nomad marcava toda assinatura digital como "não verificada" (o Windows PowerShell herdava os módulos do PowerShell 7).
- O crédito passa a ser "Created by: brunovrl08".

## 7.4

- O Nomad descobre se está instalado no PC ou rodando de um HD externo, e só usa a proteção do HD no modo portátil.
- Manifesto com a assinatura do autor sobre o código: código trocado com o manifesto refeito não abre.
- Versão pública separada da de desenvolvedor (`construir.py`): o app de todo mundo não tem nomad-D nem comandos de manutenção.
- Motor ou modelo faltando não impedem a abertura: o Nomad abre sem IA e avisa.
