# Novidades do Nomad

Cada versão publicada tem aqui a sua seção `## X.Y`. O GitHub Actions copia a seção para a página da Release.

## 8.3

- **Janelinhas mais simples:** título e resumo curto do que está sendo pedido (não mais o texto copiado da conversa), letra maior e só botões. O campo de digitar aparece apenas nas confirmações fortes (CONCORDO, ATUALIZAR, APAGAR LOGS, NAO OFICIAL, número de itens), que continuam digitadas por segurança, e nas perguntas abertas (um link, um caminho).
- **O Nomad acha pastas e arquivos pelo nome, em código:** quando você cita um nome ("a pasta projeto romeo"), o Nomad procura nas suas pastas (Área de Trabalho, Documentos, Downloads...) e na quarentena e entrega à IA o caminho real ou o id. A IA não precisa mais pedir o caminho nem o código.
- **Caminho inventado é corrigido:** se a IA propõe um caminho que não existe, mas o nome bate com um único item das suas pastas, o Nomad troca pelo caminho real e mostra a troca. O porteiro continua decidindo sobre o caminho corrigido.
- **Quarentena aceita nomes:** `quarentena.ler`, `restaurar` e `apagar` (e `/quarentena restaurar Projeto Romeo`) aceitam o nome da pasta ou do arquivo, além do id. Se o nome for ambíguo, o Nomad lista as opções em vez de adivinhar.

## 8.2

- **Idioma na primeira abertura:** antes de tudo, o Nomad pergunta se você prefere português ou inglês, avisando que dá para mudar depois (Ajustes ou `/idioma`).
- **Perguntas em janelinha, em qualquer aba:** aviso de acesso, escolha da edição, confirmações e menus aparecem numa janelinha por cima do aplicativo, também na Conversa. "Ver na Conversa" esconde a janelinha para ler a conversa; em outra aba ela volta.
- **Quarentena:** `quarentena.listar` mostra o id de cada arquivo dentro das pastas isoladas, e `quarentena.ler` aceita o id de uma pasta (lê até 10 arquivos dela). Antes, a IA não conseguia analisar o que estava dentro de uma pasta isolada.

## 8.1

- **Instalador (`NomadSetup.exe`):** instala em `%LOCALAPPDATA%\Nomad`, sem administrador, com atalhos **Nomad** e **Atualizar Nomad** no menu Iniciar (e na área de trabalho, opcional). Instalar por cima mantém registros, quarentena, configurações e a IA baixada. Desinstalar remove o programa e pergunta se apaga também os dados (padrão: não).
- **Sem janela preta e sem .exe próprio:** os atalhos abrem o `pythonw.exe` do Python portátil (assinado pela Python Software Foundation) com o `inicio.py`, que confere tudo antes. A barra de tarefas mostra o ícone do Nomad.
- **Oficial continua oficial:** o instalador é montado a partir do pacote `.nomad` assinado (`montar_instalador.py`); o Python portátil entra no manifesto sem mexer na assinatura do código.
- **GitHub Actions:** todo pull request monta um instalador de teste, instala em silêncio, confere o `/status`, abre o aplicativo e desinstala (com e sem apagar os dados). Ao publicar uma versão, o `NomadSetup.exe` oficial vai para a Release junto com o `.nomad`.
- Assinatura de código (Smart App Control): o fluxo está pronto para a SignPath Foundation; até a aprovação, o instalador sai sem assinatura.

## 8.0

- **O aplicativo do Nomad:** janela nova (CustomTkinter) com barra lateral: Início, Conversa, Verificar, Quarentena, Histórico e Ajustes. Abre com `--janela`, como antes; a janela de chat antiga continua com `--classica` e entra sozinha se o aplicativo não abrir.
- **Início com os dados do PC:** processador, placa de vídeo, memória RAM, disco, sistema, tempo ligado, rede, processos e quarentena, atualizados a cada 2 segundos. Só leitura, sem administrador e sem internet.
- **Conversa como segunda aba**, com tudo o que a janela de chat tinha.
- **Abas que funcionam sozinhas:** Verificar (mineradoras, ransomware, processos pesados), Quarentena (Restaurar e Apagar), Histórico (Desfazer uma ação ou o pedido inteiro) e Ajustes (edição, idioma, explicação, sons, fundo translúcido e manutenção). O resultado aparece na aba; confirmações aparecem numa janelinha por cima dela (as fortes continuam digitadas).
- Comandos novos: `/procurar mineradoras|ransomware|processos`, `/quarentena apagar <id>` (vai para a Lixeira, só pelo usuário), `/historico desfazer <id>` e `/historico pedido <id>`, `/fundo ligado|desligado`.
- **Análise em código dos arquivos lidos** (`analise_estatica.py`): procura código escondido (base64 executado, comando codificado do PowerShell, baixar e executar, executar texto montado na hora), decodifica o base64 sem executar e marca quando o arquivo afirma ser seguro (isso não é prova). O resultado vai para a IA como aviso do Nomad e aparece para o usuário DEPOIS da resposta da IA, escrito pelo código: a IA não consegue baixar esse nível, com qualquer prompt ou modelo.
- **Analisar o que está na quarentena:** ferramenta `quarentena.ler` (pelo id, só leitura, confere o SHA-256 antes, conteúdo como dado não confiável) e botão **Analisar** na aba Quarentena, que pede a análise à IA na Conversa.
- **Quarentena de pastas:** `quarentena.isolar` aceita pastas (cada arquivo isolado, a pasta anotada); a aba Quarentena mostra a pasta num cartão só, com Restaurar a pasta e Apagar.
- **Correções de segurança na IA:** o porteiro bloqueia mover, criar ou renomear para uma pasta "quarentena" que não é a do Nomad (isso não isolava nada); o aviso "precisa de administrador" não aparece mais para pastas soltas na raiz do C: (como C:\NOMAD), onde o usuário consegue gravar; o prompt manda usar exatamente as pastas do usuário (a Área de Trabalho pode estar no OneDrive) e diz que o Nomad nunca consegue administrador sozinho; etiquetas de cor sem fechamento somem do texto. Quando a IA usa o caminho padrão de uma pasta do usuário que mudou de lugar (ex.: `C:\Users\X\Desktop` com a Área de Trabalho no OneDrive), o Nomad troca pelo lugar real e mostra a troca; o porteiro avalia o caminho já corrigido.
- **Fundo translúcido do Windows 11** (ex.: Windhawk): o aplicativo percebe o vidro e se ajusta (cantos desenhados de outro jeito, fundo de vidro, cartões sólidos).
- **Logo nova** ("Porteiro N") e cores do aplicativo tiradas dela. A edição Nomad passa de ciano para azul.
- O CustomTkinter, o darkdetect e o packaging vão junto em `nomad/_libs` (conferidos com os hashes do PyPI e cobertos pelo manifesto).

## 7.9

- **Saiu o nomad-D**, junto com a distribuição de desenvolvedor e os comandos `/assinar_manifesto`, `/proteger` e `/destravar` do chat. Existe só a versão pública. No modo portátil, `iniciar_nomad.bat /proteger` e `/destravar` continuam existindo.
- **O nomad-P agora se chama Nomad**: banner NOMAD, prompt `nomad>`, mesma cor ciano. O nomad-L e o nomad-0 continuam com esses nomes.
- **Mais botões na janela:** menu "Mais" com os outros comandos; seletor de arquivo e de pasta no Atualizar Nomad e na exportação dos registros; Histórico e Quarentena com um botão por item. As confirmações fortes continuam digitadas.
- Motor e modelo copiados de outra cópia são aceitos sozinhos se o SHA-256 bater com a lista oficial de downloads (o arquivo é conferido inteiro uma vez e entra no manifesto).
- Para testar uma cópia do código: `python construir.py publica`.

## 7.8

- **Programa Atualizar Nomad** (`nomad/atualizar.py`): funciona mesmo com o Nomad quebrado. Menu com versão oficial, outro link ou arquivo, outra instalação, voltar à versão anterior e reparar. Na janela, com botões.
- Versões não oficiais podem ser instaladas por qualquer pessoa (antes, só pelo nomad-D), sempre depois de um aviso forte e de digitar NAO OFICIAL.
- Um Nomad com arquivos alterados pode ser consertado reinstalando a versão oficial (mesmo que seja a mesma versão).
- Voltar à versão anterior pelo backup guardado a cada atualização (digitando VOLTAR).
- O reparo baixa motor e modelo pela lista oficial de downloads.
- O `/atualizar` do chat usa o mesmo código e o mesmo menu.

## 7.7

- **Primeira abertura que baixa o que falta:** o motor certo para o PC e o modelo da edição escolhida, com barra de progresso, tempo restante, Cancelar, retomada e conferência de SHA-256 contra a lista oficial (`nomad/downloads.json`, coberta pela assinatura).
- Só HTTPS, só GitHub e Hugging Face. Depois do download o Nomad continua OFICIAL.
- Novo comando `/baixar`. Trocar de edição com `/versao` oferece o download do modelo que faltar.
- O modelo Normal padrão passa a ser o Qwen3.5 9B Q4_K_M (sem trocar por quantização menor).
- Python portátil com Tkinter (montado e testado no GitHub Actions) para o instalador.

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
