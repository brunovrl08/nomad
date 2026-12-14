# NOMAD

Assistente de segurança e gerenciamento de arquivos para Windows, que roda 100% offline. Pode ficar **instalado no PC** (app) ou rodar de um **HD externo** (portátil).

Created by: brunovrl08

> **Estado atual: versão 8.2 (idioma na primeira abertura, perguntas em janelinha, leitura de pastas na quarentena)**
> - Etapa 1: estrutura de pastas, porteiro (núcleo de segurança), `regras.json` e testes.
> - Etapa 2: autoproteção (integridade e manifesto), consentimento e identificação do PC.
> - Etapa 3: `verificar_pc.bat`, `modelos.json`, escolha automática de versão e medição de desempenho.
> - Etapa 4: tela de abertura (banner), interface do chat e comandos internos.
> - Etapa 4.5: atualização do Nomad por pacote assinado (`/atualizar`).
> - Etapa 5: a IA conversa (motor KoboldCpp + Qwen), ciclo de ferramentas pelo porteiro, defesas contra prompt injection, listar e ler arquivos.
> - Extra: três edições (hoje: Nomad, nomad-L e nomad-0), menu de abertura, português e inglês (`/idioma`), atualização de outra cópia do Nomad.
> - Etapa 6: ferramentas de arquivos completas, Lixeira, quarentena, logs, `/desfazer`, `/historico`, `/simular` e `/logs`.
> - Etapa 7.0: processos (listar, detalhes, encerrar), detector de mineradoras e detector de ransomware. Persistência, configurações do sistema e `/diagnostico` chegam na 7.1 e 7.2.
> - **Etapa A (7.4):** modo instalado ou portátil, manifesto assinado pelo autor, distribuição pública separada da de desenvolvedor (`construir.py`). Ver "Aplicativo: etapa A" abaixo.
>
> - **Etapa A.2 (7.5):** a assinatura oficial só existe no GitHub (`assinar.py`, fluxos do GitHub Actions); a fonte oficial passa a ser o GitHub Releases, sem Google Drive; fim do `/empacotar`. Ver "Atualização do Nomad" abaixo e `PUBLICAR.md` na raiz do repositório.
>
> - **Etapa B (7.6):** janela gráfica de chat (tema escuro), com botões, botão Parar e aviso quando o Nomad espera você. Ver "Janela de chat" abaixo.
>
> - **Etapa C (7.7):** a primeira abertura baixa o motor e o modelo da edição escolhida, com retomada e conferência de SHA-256; comando `/baixar`; Python portátil com Tkinter montado no GitHub Actions. Ver "Primeira abertura e downloads" abaixo.
> - **Etapa D (7.8):** programa Atualizar Nomad (`nomad/atualizar.py`), que funciona mesmo com o Nomad quebrado: versão oficial, outro link ou arquivo (não oficial para qualquer pessoa, com NAO OFICIAL digitado), outra instalação, voltar à versão anterior e reparar. Ver "Atualizar Nomad" abaixo.
>
> - **8.0:** o aplicativo do Nomad (CustomTkinter): barra lateral com Início, Conversa, Verificar, Quarentena, Histórico e Ajustes; tela Início com os dados do PC; logo e cores novas. Ver "O aplicativo (8.0)" abaixo.
>
> - **8.1 (Etapa E):** instalador `NomadSetup.exe`: instala em `%LOCALAPPDATA%\Nomad` sem administrador, atalhos que abrem o `pythonw.exe` assinado (sem janela preta), ícone do Nomad na barra de tarefas, desinstalação que pergunta antes de apagar os dados.
>
> Próxima etapa: 7.1 e 7.2 (persistência, configurações do sistema e diagnóstico).
>
> As outras ferramentas chegam nas próximas etapas. Este README cresce a cada etapa.

---

## Como testar

1. Instale o **Python 3.12 (64 bits)** de python.org, só para os testes desta fase. Nas etapas C e E o Python portátil passa a vir com o app.
2. Extraia o zip do código numa pasta **vazia**. Nunca extraia por cima de uma versão antiga. Ficam lado a lado a pasta `NOMAD` e o `construir.py`.
3. Dê dois cliques em `NOMAD\nomad\testes\rodar_testes.bat`. O esperado é `OK` no final.
4. Monte a cópia para testar: `python construir.py publica`. Ela fica em `dist\NOMAD_8.0_publica\NOMAD`, já com o manifesto.
5. Para testar com IA, copie as pastas `motor` e `modelo` para dentro dessa pasta. O Nomad confere esses arquivos com a lista oficial de downloads e aceita sozinho os que baterem.
6. Abra com `.\iniciar_nomad.bat --janela` (dentro de `dist\NOMAD_8.0_publica\NOMAD`). Ela aparece como **NÃO OFICIAL**, e isso é esperado: só as versões publicadas pelo GitHub são oficiais.
7. Para testar o **modo instalado**, crie um arquivo vazio `instalacao.json` ao lado de `iniciar_nomad.bat` e abra de novo. Apague o arquivo para voltar ao modo portátil.

Alguns testes podem aparecer como `skipped`, e isso é esperado:

- Criar **symlink** exige o *Modo de Desenvolvedor* do Windows ou administrador. Junctions, que o malware mais usa, não exigem e são testadas sempre.
- **Nomes 8.3** podem estar desativados no disco.

Os testes de Windows real só mexem em pastas temporárias:

- criam junctions, symlinks, hardlinks e uma unidade `subst` apontando para pastas do sistema;
- aplicam e removem permissões NTFS numa cópia de teste.

**Nada do sistema é alterado.**

---

## Atualizar Nomad (Etapa D, versão 7.8)

Um programa separado, que abre mesmo quando o Nomad está quebrado (ele não passa pelo `inicio.py` nem pelo chat). Até a Etapa E, abra assim, dentro da pasta `NOMAD`:

```
python -I -B -X utf8 nomad\atualizar.py              (janela)
python -I -B -X utf8 nomad\atualizar.py --terminal   (sem janela)
```

Na Etapa E ele vira o `AtualizarNomad.exe` assinado, com atalho no menu Iniciar. O `/atualizar` do chat (e o botão Atualizar da janela) usa o mesmo código e o mesmo menu.

Antes de tudo, ele confere o Nomad e mostra se é OFICIAL ou NÃO OFICIAL.

- **[1] Versão oficial (recomendada):** baixa a mais nova dos Releases do GitHub. Só aceita o pacote com a assinatura do GitHub. Num Nomad com arquivos alterados, reinstala mesmo que seja a mesma versão.
- **[2] Outro link ou arquivo:** link do GitHub de outra pessoa ou arquivo `.nomad`/`.zip`. Sem a assinatura oficial é NÃO OFICIAL: qualquer pessoa pode instalar, depois de um aviso forte e de digitar `NAO OFICIAL`. Num Nomad com arquivos alterados, não é aceito.
- **[3] Outra instalação:** atualiza outra cópia (outra pasta ou HD), que precisa estar íntegra.
- **[4] Voltar à versão anterior:** usa o backup guardado a cada atualização (em `pcs/<id>/atualizacoes`). Mostra a versão e se ela era oficial, e pede para digitar `VOLTAR`.
- **[5] Reparar:** baixa de novo o que estiver faltando: o código pelo pacote oficial; o motor e o modelo pela lista oficial de downloads. Arquivos alterados não são "aprovados": use [1].

Se os arquivos do próprio atualizador foram alterados, ele avisa e para: nesse caso, reinstale o Nomad pelo instalador oficial.

O Nomad não procura versões novas sozinho: só quando você usa o Atualizar Nomad ou o `/atualizar`.

---

## Primeira abertura e downloads (Etapa C, versão 7.7)

Depois do consentimento e da escolha da edição, se faltarem o motor de IA ou o modelo dessa edição, o Nomad mostra o que vai baixar (tamanho e espaço livre) e pergunta antes, porque usa a internet.

- **Só o necessário:** o motor certo para o PC (com CUDA, sem CUDA ou para PC antigo) e o modelo da edição escolhida: o Normal (Qwen3.5 9B Q4_K_M) no Nomad e o Lite (Qwen3.5 4B Q4_K_M) no nomad-L. Um modelo da mesma versão que já esteja na pasta `modelo` conta, e nada é baixado de novo.
- **Lista oficial:** `nomad/downloads.json` diz o endereço, o tamanho e o SHA-256 de cada arquivo. Ela faz parte do código, então também é coberta pela assinatura do GitHub. O motor vem das releases do KoboldCpp no GitHub; os modelos, do Hugging Face, num commit fixo.
- **Segurança:** só HTTPS e só GitHub e Hugging Face, inclusive nos redirecionamentos. Cada arquivo só entra no Nomad se o tamanho e o SHA-256 baterem com a lista; antes disso, nada é executado.
- **Retomada:** o download fica em `config/baixando/` e continua de onde parou se a internet cair, se você clicar em Cancelar ou se fechar o Nomad.
- **Continua OFICIAL:** os arquivos baixados entram no manifesto, e a assinatura do GitHub (que cobre o código) continua valendo. A impressão digital muda, e o Nomad mostra a nova.
- **Recusou ou falhou:** o Nomad abre sem IA (nomad-0) e avisa. Use `/baixar` quando quiser, ou troque de edição com `/versao` (ele oferece o download do modelo que faltar).
- **Arquivos diferentes da lista:** um motor ou modelo trocado à mão no lugar de um item da lista aparece como aviso no `/status`.

O Python portátil (Python 3.12.10 "embeddable" de python.org, com o SHA-256 conferido, mais o Tkinter) é montado pelo `python_portatil.py` no GitHub Actions, que também confere que a janela abre com ele. Ele vai dentro do instalador na Etapa E.

---

## O aplicativo (8.0)

`iniciar_nomad.bat --janela` (e, no app instalado, o atalho) abre o **aplicativo do Nomad**: uma janela com barra lateral, nas cores da logo (azul e violeta). Se ele não puder abrir, o Nomad abre a janela de chat antiga (também com `--classica`), e, se nem ela abrir, continua no terminal.

- **Barra lateral:** a logo, as abas e, embaixo, o nome com a versão, OFICIAL ou NÃO OFICIAL, o idioma e a edição (na cor dela). Nunca o nome do modelo de IA.
- **Início:** os dados do PC, atualizados a cada 2 segundos: uso do processador, da placa de vídeo (só NVIDIA mostra o uso; as outras mostram o nome), da memória RAM e do disco do Windows, o sistema, há quanto tempo o PC está ligado, se há rede, os processos rodando e os arquivos em quarentena. Tudo só leitura, sem administrador e sem internet (`nomad/dados_pc.py`). A faixa de cima mostra se o Nomad está íntegro e é OFICIAL; ela não inventa uma verificação do PC que ainda não existe.
- **Conversa** (a segunda aba): a mesma conversa da janela de chat, com os mesmos botões. Enquanto o Nomad abre (aviso, edições), o aplicativo fica nela. Quando o Nomad fica pronto, vai para o Início.
- **Verificar:** procurar mineradoras, sinais de ransomware e os processos mais pesados (`/procurar`), com o resultado na própria aba. A verificação completa com antivírus chega na etapa 10.
- **Quarentena:** pastas isoladas inteiras aparecem num cartão só (Restaurar a pasta recria tudo no lugar). A lista dos arquivos isolados (nome, de onde vieram, data, tamanho, SHA-256), com **Restaurar** e **Apagar**. Apagar (`/quarentena apagar <id>`, só pelo usuário) manda o arquivo para a Lixeira do Windows, ainda com a extensão trocada; o Nomad não desfaz isso.
- **Histórico:** as ações agrupadas por pedido, com **Desfazer** em cada uma e **Desfazer o pedido inteiro** (`/historico desfazer <id>` e `/historico pedido <id>`).
- **Ajustes:** o resumo das três edições, Trocar a edição, escolhas diretas de idioma, jeito de explicar, sons e fundo translúcido, e os botões de manutenção (Atualizar, Baixar a IA, Modelos, Status, Registros, Ajuda).
- **Sem ir para a Conversa:** os botões das abas mandam o comando / ao núcleo e o resultado aparece na aba. Se o Nomad pedir confirmação, aparece uma janelinha por cima da aba, com os mesmos botões; confirmações fortes continuam digitadas. A Conversa mostra uma linha com o que cada aba pediu (ex.: `[Quarentena] /quarentena restaurar ...`), e tudo vai para os registros como sempre.
- **Fundo translúcido (Windows 11, ex.: Windhawk "Translucent Windows"):** quando a janela ganha o fundo de vidro, o aplicativo desenha os cantos de outro jeito e deixa o fundo como vidro, com os cartões sólidos. `/fundo ligado|desligado` (ou Ajustes) escolhe; enquanto você não escolher, o Nomad segue o que o Windows fizer na janela. Vale ao abrir de novo: depois de trocar, o aplicativo oferece **Reiniciar agora** ou **Deixar para depois**. A escolha fica em `config/aplicativo.json`.
- **Logo e cores:** o "Porteiro N" (`nomad/recursos/`, também como ícone do Windows). A cor da edição Nomad passa a ser azul; o nomad-L continua verde e o nomad-0 vermelho. Verde, amarelo e vermelho continuam querendo dizer protegido, suspeito e ameaça.
- O CustomTkinter (licença MIT) vai junto em `nomad/_libs`, com o darkdetect e o packaging, e está no manifesto como todo o resto (ver `nomad/_libs/LEIA-ME.txt`).

---

## Janela de chat (Etapa B, versão 7.6)

Para abrir na janela: num terminal dentro da pasta `NOMAD`, rode `iniciar_nomad.bat --janela`. No app instalado (etapa E), o atalho já abre a janela, sem terminal. Se a janela não puder abrir, o Nomad continua no terminal e avisa.

- **Barra de cima:** só a edição (Nomad, nomad-L ou nomad-0, na cor dela), se a versão é OFICIAL ou NÃO OFICIAL, o idioma (PT ou EN) e o nome com a versão (ex.: Nomad 7.6). O nome do modelo de IA aparece só no `/modelo`.
- **Conversa:** as mesmas cores do terminal, em fonte de largura fixa.
- **Botões conforme a pergunta:** Sim/Não, as edições no menu de abertura, opções como Exportar/Apagar. Confirmações fortes (CONCORDO, ATUALIZAR, APAGAR LOGS, NAO OFICIAL, VOLTAR e o número de itens) continuam **digitadas**: nunca viram botão.
- **O Nomad espera você:** quando há uma pergunta, a área de resposta fica amarela e pisca uma vez.
- **Resposta ao vivo:** a resposta da IA aparece enquanto ela escreve. As limpezas de sempre continuam (sem códigos de controle, sem emojis), e o raciocínio e as ações da IA nunca aparecem por esse caminho.
- **Parar:** enquanto o Nomad trabalha (inclusive a IA respondendo), o botão Parar faz o mesmo que o Ctrl+C: interrompe só aquela tarefa, e o chat continua.
- **Barra de progresso** de verdade, com o tempo que falta e um botão Cancelar.
- **Botões de comando:** Status, Edição, Idioma, Modo técnico/leigo, Atualizar e o menu **Mais** (Baixar a IA, Desfazer, Histórico, Quarentena, Nova conversa, Modelos, Simulação, Sons, Registros, Ajuda, Limpar e Sair). Eles só digitam o comando para você; todos os comandos `/` continuam funcionando digitados.
- **Sem digitar caminhos nem números (7.9):** "Outro arquivo" e "Outra instalação" do Atualizar Nomad e a exportação dos registros abrem o seletor de arquivo ou pasta do Windows; o Histórico mostra as últimas ações como botões; a Quarentena mostra um botão por arquivo isolado.
- **Fechar no X** com uma tarefa rodando pergunta antes. O motor da IA fecha junto.

A janela é só uma interface: o núcleo, o porteiro e os comandos são os mesmos do terminal. Nenhum botão executa nada por conta própria.

---

## Usando o Nomad

Para abrir, dê dois cliques em `iniciar_nomad.bat`. A abertura segue esta ordem:

1. mostra a tela de inicialização com **NOMAD e a versão** em letras grandes (ex.: NOMAD 5.7);
2. o Nomad confere os próprios arquivos;
3. pede o consentimento do dono do PC;
4. mostra o **menu de edições**;
5. limpa a tela e mostra **só o banner** da edição escolhida.

### As três edições

| Edição | Para quem | IA | Cor |
|---|---|---|---|
| **Nomad** | todos (versão normal; antes "nomad-P") | modelo da versão Normal | azul (desde a 8.0) |
| **nomad-L** | todos, em PCs mais fracos | modelo da versão Lite | verde |
| **nomad-0** | sem IA (Modo de Emergência) | nenhuma | vermelho |

- O menu marca a edição **recomendada** para o PC (Enter escolhe ela). Escolher o Nomad num PC fraco pede confirmação.
- No menu, `I` troca o idioma (português ou inglês). Na janela, use o botão English/Português da barra de baixo.
- O nomad-D (desenvolvedor) foi retirado na versão 7.9. Não existe senha: nenhum comando cria uma versão oficial.
- O prompt é `nomad>`, `nomad-L>` ou `nomad-0>`, na cor da edição.
- Quando a IA não pode rodar (PC fraco, modelo ausente, falha ao carregar), o Nomad e o nomad-L viram **nomad-0**. Se a IA falhar no meio do uso, o Nomad oferece descer: Nomad → nomad-L → nomad-0.
- Porteiro, permissões, quarentena, logs e autoproteção são **iguais nas três**.

Linhas que começam com `/` são **comandos** e só você pode acioná-los, nunca a IA. Todo o resto é conversa com a IA.

| Comando | O que faz |
|---|---|
| `/ajuda` | lista os comandos desta edição |
| `/status` · `/status completo` | integridade, impressão digital, este PC, edição, IA, modelo, desempenho |
| `/versao` | abre o mesmo menu da abertura para trocar de edição (Nomad, nomad-L ou nomad-0) |
| `/idioma pt\|en` | português ou inglês (a IA também passa a responder no idioma escolhido) |
| `/som [ligar\|desligar]` | sons de aviso do Windows: um quando o Nomad pede confirmação, outro quando termina uma tarefa (ligado por padrão) |
| `/modelo` | modelos do `modelos.json` e qual está em uso |
| `/modo leigo` · `/modo tecnico` | jeito de explicar (fica salvo para este PC) |
| `/atualizar [link ou arquivo]` | o mesmo menu do Atualizar Nomad: versão oficial, outro link ou arquivo, outra instalação, voltar, reparar |
| `/baixar` | baixa o motor e o modelo de IA desta edição |
| `/pensamento [mostrar\|esconder]` | mostra ou esconde o raciocínio da IA |
| `/nova` | começa uma conversa nova (a IA esquece a anterior) |
| `/limpar` · `/sair` | limpa a tela · fecha |
| `/logs` | exporta ou apaga os registros deste PC (apagar pede confirmação forte) |

Os outros comandos do projeto (`/quarentena`, `/diagnostico`, `/relatorio`...) já aparecem no `/ajuda`, com a etapa em que vão chegar.

Para sair, use `/sair` ou aperte **Ctrl+C duas vezes**. Na janela, todos esses comandos também estão nos botões da barra de baixo e no menu **Mais**.

### Idioma

`/idioma en` muda a interface e as respostas da IA para inglês; `/idioma pt` volta para português. A escolha fica salva para cada PC. Mensagens técnicas mais internas (detalhes de integridade, motivos do porteiro, erros de download) ainda aparecem em português e vão sendo traduzidas nas próximas etapas.

---

## Aplicativo: etapa A (versão 7.4)

### Instalado ou portátil

O Nomad descobre sozinho como está rodando (`nomad/local.py`):

| Modo | Como ele sabe | O que muda |
|---|---|---|
| **instalado** | existe `instalacao.json` ao lado da pasta `nomad\` (o instalador cria, na etapa E) | sem permissões NTFS, sem bloqueio de autorun, sem inspeção da raiz da unidade; `iniciar_nomad.bat /proteger` e `/destravar` não existem; o aviso de consentimento fala "instalado neste computador" |
| **portátil** | não existe esse arquivo | igual às versões anteriores, no HD |

O `instalacao.json` fica fora do manifesto. No HD protegido, a raiz é somente leitura, então um vírus não consegue criar esse arquivo para desligar a proteção do HD. Porteiro, quarentena, logs e integridade são iguais nos dois modos.

### Manifesto assinado

O manifesto agora pode levar a **assinatura do autor** (Ed25519) sobre o código: a lista de caminhos, tamanhos e SHA-256 de tudo dentro de `nomad\`. Motor, modelos e Python ficam fora dessa assinatura (os hashes deles vêm assinados no pacote oficial).

| Estado (`/status`) | Quando | O que o Nomad faz |
|---|---|---|
| **OFICIAL** | a assinatura confere com o código | abre normalmente |
| **NÃO OFICIAL** | sem assinatura (cópia montada à mão ou versão não oficial instalada) | abre com um aviso em vermelho |
| **ASSINATURA INVÁLIDA** | existe assinatura, mas o código mudou | **não abre**: é sinal de que alguém trocou o código e refez o manifesto |

Quem assina:
- **Só o GitHub Actions** do repositório oficial assina, depois da aprovação do autor (`assinar.py`). O pacote leva a assinatura do código. Depois de um `/atualizar` oficial, o manifesto refeito no PC recebe essa assinatura e continua OFICIAL.
- O `construir.py` gera cópias com manifesto **sem** assinatura, para testes locais (NÃO OFICIAL).

Limite honesto: um vírus que consiga gravar na pasta do Nomad pode apagar a assinatura junto com o código. Nesse caso o Nomad abre, mas mostra **NÃO OFICIAL** em vermelho na abertura e no `/status`. Por isso, se aparecer NÃO OFICIAL numa cópia que era oficial, reinstale pela fonte oficial.

### Motor e modelos que ainda não foram baixados

No app, o motor e o modelo chegam depois da instalação. Se **só** eles estiverem faltando, o Nomad oferece baixar e, se você recusar, abre sem IA (nomad-0) com um aviso; o `/status` lista o que falta. Arquivos **alterados** ou **adicionados** continuam impedindo a abertura, como sempre.

### Distribuição (só a pública, desde a 7.9)

O `construir.py` (fica **fora** da pasta `NOMAD`, ao lado dela) gera o Nomad a partir do código-fonte:

```
python construir.py publica     → dist\NOMAD_8.0_publica\NOMAD  e  dist\NOMAD_7.9_publica.zip
```

A pasta já tem um manifesto **sem** assinatura (NÃO OFICIAL), para testar. O zip é o que o GitHub Actions assina. Os testes (`nomad\testes`) não vão para o app. Antes de terminar, o `construir.py` **confere** que os testes não estão lá e que o Nomad carrega só com as edições Nomad, nomad-L e nomad-0. Se algo falhar, nada é gerado.

O nomad-D, a distribuição de desenvolvedor e os comandos `/assinar_manifesto`, `/proteger` e `/destravar` do chat foram retirados na 7.9. No modo portátil (HD), `iniciar_nomad.bat /proteger` e `iniciar_nomad.bat /destravar` continuam existindo.

**Publicar uma versão oficial:** só pelo GitHub. Veja `PUBLICAR.md` na raiz do repositório.

---

## Processos, mineradoras e ransomware (Etapa 7.0)

Peça em linguagem normal ("o PC está lento", "a ventoinha não para", "tem mineradora aqui?", "meus arquivos mudaram de nome"). A IA usa estas ferramentas, todas **só de leitura**, menos encerrar:

| Ferramenta | O que faz | Nível |
|---|---|---|
| `processos.listar` | processos com CPU, RAM, GPU, assinatura digital e sinais suspeitos | 🟢 |
| `processos.detalhes` | caminho, assinatura, SHA-256, quem abriu, linha de comando, conexões de rede e sinais | 🟢 |
| `processos.encerrar` | encerra um processo (não pode ser desfeito) | 🟡 |
| `mineradoras.verificar` | observa os processos por 5 s (até 30) procurando mineradoras | 🟢 |
| `ransomware.verificar` | procura sinais de ransomware nas pastas pessoais ou numa pasta escolhida, como um HD de dados (últimas 24 h, até 72), e nos processos | 🟢 |

**De onde vêm os dados:** o `psutil` lê processos, CPU, RAM, pai, linha de comando, gravação em disco e conexões. A assinatura digital e o uso de GPU por processo vêm do PowerShell do próprio Windows, com um script fixo do Nomad; os caminhos entram por um arquivo JSON, nunca colados no comando, para um nome de arquivo malicioso não virar código. O tempo ocioso (quanto tempo ninguém mexe no mouse/teclado) vem da API do Windows.

**O psutil vai junto com o Nomad** (`nomad/_libs/psutil`, versão 7.0.0 do PyPI para Windows, sem os testes; origem e SHA-256 em `nomad/_libs/LEIA-ME.txt`). Nada é instalado no PC: a pasta entra no fim do `sys.path` e está no manifesto, então é conferida como o resto do Nomad. Uma atualização nunca regrava um arquivo igual, e uma biblioteca em uso que precise ser trocada é movida para o backup da atualização em vez de sobrescrita (o Windows não deixa sobrescrever uma `.pyd` carregada).

**Sinais** (regras em código, sem IA). Cada sinal é um fato observado, marcado como forte ou fraco:
- fortes: assinatura inválida; sem assinatura rodando de AppData/Temp/Downloads; nome imitando processo do Windows (`svch0st.exe`, `scvhost.exe`); nome do Windows fora da pasta do Windows; minerador conhecido; parâmetros de mineração na linha de comando; conexão para porta de pool (3333, 4444, 5555, 14444...); PowerShell/CMD com comando codificado ou que baixa algo; script aberto pelo Word/Excel/Outlook; comando que apaga as cópias de segurança do Windows;
- fracos: sem assinatura; CPU ou GPU alta (com destaque se o PC está parado); gravação muito alta no disco.
Programas assinados pela Microsoft não recebem sinais fracos de uso. Classificação preliminar: **SUSPEITO** (algum sinal forte ou 3+ sinais) ou **ATENÇÃO** (2 sinais fracos). **Nada disso é "confirmado"**: a confirmação vem com antivírus, VirusTotal, YARA ou análise de código (Etapas 10 e 11). A nota de 0 a 100 chega na Etapa 8.

**Ransomware**: procura rajadas de modificação (300+ arquivos em 10 minutos), extensões desconhecidas ou de ransomware em massa (`foto.jpg.wxyz`), arquivos `.jpg/.pdf/.docx` cujo começo não bate com o tipo (conteúdo cifrado), bilhetes de resgate em várias pastas e processos apagando as cópias de segurança. Só lê nomes, datas e os primeiros 16 bytes de alguns arquivos; para em 15 s ou 400 mil arquivos e avisa quando o resultado ficou parcial.

**Encerrar** passa pelo porteiro: processos essenciais do Windows, o Defender e o próprio Nomad são 🔴; os outros pedem "sim", com aviso de que não dá para desfazer. Logo antes de encerrar, o porteiro confere que o PID ainda é o mesmo processo (mesmo horário de início e executável). Sem administrador, o Windows não deixa encerrar processos de outros usuários nem ver o caminho de alguns processos do sistema; o Nomad avisa em vez de dizer que está tudo limpo.

---

## Arquivos, quarentena, logs e desfazer (Etapa 6)

### O que a IA pode fazer com arquivos

| Ação | Nível |
|---|---|
| listar, buscar por nome (`*.exe`, pedaço do nome), ler, calcular hash | livre |
| criar arquivo ou pasta **nova** (nunca sobrescreve) | livre |
| mover, renomear (nunca por cima de algo que já existe) | confirmação |
| sobrescrever o conteúdo (guarda uma cópia do original para desfazer) | confirmação |
| apagar: **sempre pela Lixeira do Windows** | confirmação |
| colocar em quarentena / restaurar da quarentena | confirmação |

O porteiro continua decidindo tudo: pastas do Windows, raiz de unidades, perfil inteiro de usuário e os arquivos do próprio Nomad seguem **bloqueados**; outros usuários e Program Files pedem confirmação. Se a Lixeira não puder receber um arquivo (pendrive sem Lixeira, arquivo grande demais), o Windows avisa antes em vez de apagar de vez.

**Ações em massa** (mais de 20 itens): a confirmação mostra a **lista completa** e exige que você digite o número de itens.

### Quarentena (`quarentena/`)

- O arquivo vai para `quarentena\` com a extensão trocada (`virus.exe` → `<id>_virus.exe.nomad_q`) e fica somente-leitura: não abre com dois cliques por engano.
- O índice (`quarentena\indice.json`) guarda origem, PC, SHA-256, tamanho e data.
- `/quarentena` lista; `/quarentena restaurar <id>` devolve ao lugar, só **no mesmo PC** de onde saiu, só se o local estiver livre, se o porteiro permitir e se o arquivo não tiver sido alterado.

### Logs (`pcs/<id>/logs/acoes_AAAA-MM.jsonl`)

Toda ação proposta pela IA fica registrada: data, ação, argumentos, nível do porteiro, decisão (executada, recusada, bloqueada, simulada, erro, desfeita), quem aprovou, tempo real e resultado. Textos longos (o conteúdo de um arquivo criado) entram só como tamanho e SHA-256.

`/logs`: **[1]** exporta os registros deste PC num `.zip` para a pasta que você escolher (um pendrive, por exemplo); **[2]** apaga, depois de você digitar `APAGAR LOGS`. Fica registrado que os logs foram apagados.

### Desfazer

- Tudo que altera arquivos guarda o necessário para ser revertido em `pcs/<id>/historico.jsonl`.
- `/desfazer`: desfaz a última ação. `/historico`: lista as ações; digite o número para desfazer uma, ou `P<n>` para desfazer o **pedido inteiro** (tudo o que a IA fez numa resposta).
- Desfazer também passa pelo porteiro e pede confirmação.
- Se algo mudou depois (o arquivo criado foi editado, a pasta criada recebeu arquivos), o Nomad **recusa** em vez de estragar o seu trabalho.

### Simulação

`/simular` liga um modo em que a IA mostra exatamente o que faria, com o nível de cada ação, e **nada é executado**. O prompt mostra `[SIMULAÇÃO]`. `/simular` de novo desliga.

---

## A IA (Etapa 5)

**O motor**

O motor é o KoboldCpp, com o modelo da versão escolhida. Ele **carrega em segundo plano** enquanto o banner aparece. Se você escrever antes de ele terminar, o chat mostra "carregando a IA..." e espera.

Como o motor é protegido:

- **Antes de ligar:** o executável do motor é conferido inteiro contra o manifesto.
- **Acesso:** o motor escuta **só em 127.0.0.1**, numa porta sorteada, e exige uma **chave secreta** que muda a cada abertura. Outros PCs e outros programas não conseguem usar a sua IA.
- **Ao fechar:** o motor fecha junto com o Nomad, mesmo se a janela for fechada no X. Assim ele não fica ocupando a placa de vídeo.
- **Registro:** a saída do motor fica em `pcs/<id>/logs/motor.log`.

Velocidade e falhas:

- Na primeira vez em cada PC, o Nomad mede a velocidade da IA (tokens/s) e guarda em `desempenho.json`.
- Se a IA não carregar ou for lenta demais, o Nomad **oferece descer de versão** em vez de travar.

**Como a IA age**

1. A IA responde com texto ou com **uma** proposta de ação, no formato `<acao>{...}</acao>`.
2. Toda proposta passa pelo **porteiro**:
   - 🟢 livre: executa;
   - 🟡 pede o seu "sim", mostrando O QUÊ, ONDE e POR QUÊ;
   - 🔴 bloqueia.
3. Limites: no máximo 8 ações por mensagem, e 3 tentativas para uma proposta com formato errado.
4. Ferramentas disponíveis por enquanto: **listar pasta** e **ler arquivo**. As outras chegam nas próximas etapas.

**Defesas contra prompt injection** (textos escondidos em arquivos tentando dar ordens à IA):

- **Marcação:** tudo que vem de arquivos entra na conversa entre marcas `<dados_nao_confiaveis id="código sorteado">`. O conteúdo é limpo para não conseguir fechar a marca nem imitar avisos do Nomad.
- **Contaminação:** depois que a IA lê algum arquivo, **qualquer alteração passa a pedir a sua confirmação**, mesmo as que seriam livres. Isso vale até `/nova`.
- **Tela:** o que a IA escreve é limpo de códigos de controle do terminal e de caracteres que invertem o texto.
- **Isolamento:** a IA não consegue acionar comandos `/`.

**Raciocínio:** o Qwen "pensa" antes de responder. O raciocínio fica escondido e aparece só "pensando...". Use `/pensamento` para ver. Ctrl+C interrompe uma resposta demorada.

**Limite conhecido:** o `koboldcpp.exe` se descompacta na pasta temporária do PC toda vez que liga. A Etapa 13 vai deixá-lo já descompactado e verificado dentro do HD.

---

## Sem senha

O Nomad não tem senha. As versões **oficiais** só são assinadas pelo GitHub do autor, com a aprovação dele (ver "Atualização do Nomad"), e nenhum comando do Nomad consegue criar uma. Quem quiser alterar o Nomad usa o código-fonte do GitHub e o `construir.py`; o que sai daí aparece sempre como **NÃO OFICIAL**.

---

## Atualização do Nomad (GitHub)

1. **Assinar (só o GitHub):** quando o autor cria uma tag `vX.Y`, o GitHub Actions roda os testes num Windows, gera a versão pública e, **depois da aprovação do autor**, assina o pacote `NOMAD_X.Y.nomad` (Ed25519) e publica nas [Releases](https://github.com/brunovrl08/nomad/releases). A chave secreta existe só como segredo do GitHub. Nenhum PC consegue criar um pacote oficial. Passo a passo em `PUBLICAR.md`.
2. **Fonte oficial:** fica em `nomad/fonte_oficial.json` (`brunovrl08/nomad`), dentro do código assinado.
3. **Atualizar (qualquer pessoa, sem senha):** use o programa Atualizar Nomad ou o `/atualizar` (o mesmo menu; veja "Atualizar Nomad" acima). Versões oficiais só são instaladas se tiverem a assinatura do autor, conferida com a chave pública gravada no código. Versões não oficiais (link do GitHub de outra pessoa ou arquivo `.nomad`/`.zip`) só depois do aviso em vermelho e de você **digitar NAO OFICIAL**.

   `/atualizar <link ou arquivo>` também funciona. Um pacote com a assinatura oficial é reconhecido como oficial; qualquer outro é tratado como não oficial.

**Números de versão:** formato `ETAPA.ATUALIZAÇÃO`, por exemplo `5.6` (etapa 5, 6ª atualização). O pacote se chama `NOMAD_5.6.nomad`. Versões antigas no formato `0.5.5` continuam sendo lidas, e qualquer versão do formato novo é considerada mais nova que elas.

O que o `/atualizar` faz, na ordem:

1. baixa só de endereços do GitHub, por HTTPS (inclusive os redirecionamentos para o armazenamento do GitHub);
2. lista os arquivos `NOMAD_<versão>.nomad` das Releases publicadas (sem rascunhos nem pré-versões) e, se você já tiver a mais nova, **não baixa nada**;
3. **interrompe o download logo no começo** se o link não tiver nada a ver com o Nomad (página da web, arquivo removido, outro tipo de arquivo);
4. confere se o conteúdo é mesmo o Nomad (estrutura, arquivos obrigatórios e versão) e se tem a **assinatura oficial**;
5. **recusa versões iguais ou mais antigas** que a instalada;
6. mostra os arquivos alterados, novos e removidos;
7. pede que você **digite ATUALIZAR**;
8. faz um backup em `pcs/<id>/atualizacoes/`, guardando os 3 últimos, e anota a atualização (oficial ou não) em `historico.jsonl`;
9. troca só o código: `nomad/`, `iniciar_nomad.bat`, `verificar_pc.bat` e `README.md`;
10. refaz o manifesto (com a assinatura do código, se a versão for oficial) e mostra a impressão digital nova;
11. fecha o Nomad, para você abrir de novo já com a versão nova.

### Arquivos faltando

Além de procurar versões novas, o `/atualizar` (com a versão **oficial**) confere se falta algum arquivo:

- **Código** (`nomad/`, `iniciar_nomad.bat`...): comparado com o pacote oficial da mesma versão.
- **Motor e modelos** (`motor/`, `modelo/`): o pacote oficial leva uma **lista assinada** com o tamanho e o SHA-256 de cada um (`extras.json` na raiz do repositório). Os que faltarem são baixados dos arquivos da mesma Release **pelo nome do arquivo**. Na etapa C, eles passam a vir direto dos donos originais (Hugging Face e KoboldCpp).
- O Nomad mostra a lista com os tamanhos e pergunta: **[S]** todos, **[E]** escolher um por um, **[N]** nenhum.
- Todo arquivo baixado é **conferido** (tamanho e SHA-256) antes de entrar no HD. Se não bater, é descartado.
- Se o próprio Nomad não abre porque **só faltam** arquivos (nada alterado), ele oferece baixá-los na hora, conferindo com o manifesto deste HD, e continua se tudo der certo.


Se der qualquer erro no meio, tudo volta a ser como era. Motor, modelos, Python, logs, quarentena e configurações nunca são tocados.

**A IA nunca participa da atualização.** Assim, um texto escondido num arquivo analisado não consegue fazer o Nomad se "atualizar" para um vírus.

O comando que baixa bases do ClamAV e regras YARA (Etapa 10) passou a se chamar `/atualizar_assinaturas`.

---

## Versões e compatibilidade (Etapa 3)

### Verificador (`verificar_pc.bat`)

Rode o verificador em qualquer PC **antes** de iniciar o Nomad. Ele é um `.bat` com PowerShell dentro, sem `.exe`. Ele funciona assim:

- **Só lê o PC:** não instala nada, não precisa de administrador nem de internet e termina em poucos segundos.
- **Grava um único arquivo:** o resultado vai para `pcs\<id_do_pc>\compatibilidade.json`, no HD.
- **O que ele confere:**
  - Windows (10/11, 64 bits);
  - RAM total e livre;
  - placa de vídeo e VRAM real, via `nvidia-smi` ou registro, porque o WMI trava em 4 GB;
  - processador e AVX2;
  - espaço livre em disco;
  - formato do HD.

Os resultados possíveis são estes:

| Resultado | Quando |
|---|---|
| ✅ **NORMAL** | VRAM ≥ 6 GB **ou** RAM ≥ 16 GB |
| ⚠️ **LITE** | abaixo disso, mas RAM ≥ 8 GB (ou RAM não detectada) |
| ❌ **EMERGÊNCIA** (sem IA) | RAM < 8 GB, ou processador sem AVX |

Ajustes de versão:

- **Sem AVX2:** o Nomad usa o motor para PCs antigos e a versão NORMAL cai para LITE.
- **Modelo MoE:** só entra com 32 GB de RAM ou mais.

Se o `compatibilidade.json` não existir ou tiver mais de 30 dias, o Nomad roda o verificador sozinho.

### Modelos (`nomad/modelos.json`)

| Versão | Modelo geral | Código |
|---|---|---|
| NORMAL | Qwen3.6 35B-A3B (MoE, se RAM ≥ 32 GB) → senão Qwen3.5 9B | Qwen3 Coder 30B-A3B (se RAM ≥ 32 GB) → senão o geral |
| LITE | Qwen3.5 4B → senão Qwen3.5 2B | o geral |

Como o Nomad escolhe o modelo:

- Em cada lista, ele usa o **primeiro modelo que existir no HD e couber na RAM**.
- Se a versão escolhida não tiver nenhum modelo, ele **desce de versão** em vez de travar.

Os motores ficam em `motor/`:

| Arquivo | Para quais PCs |
|---|---|
| `koboldcpp.exe` | NVIDIA |
| `koboldcpp-nocuda.exe` | AMD, Intel ou só processador |
| `koboldcpp-oldpc.exe` | processadores sem AVX2 |

Para trocar um modelo:

1. Coloque o `.gguf` na pasta indicada.
2. Ajuste o `arquivo` no `modelos.json`.
3. Gere a cópia de novo com `python construir.py publica` (o modelo que não está na lista oficial de downloads precisa entrar no manifesto: copie-o para a pasta antes de rodar o `construir.py`, ou ele vai impedir a abertura).

A versão da IA vem da edição escolhida no menu: o Nomad usa a Normal e o nomad-L usa a Lite.

### Desempenho (`pcs/<id>/desempenho.json`)

Na primeira vez em cada PC, o Nomad mede algumas velocidades, que depois servem para estimar o tempo das tarefas:

- leitura do HD;
- leitura do disco do Windows, direto do disco e sem o cache da memória;
- velocidade de hash.

A velocidade da IA (tokens por segundo) é medida a partir da Etapa 5.

---

## Autoproteção (Etapa 2)

O HD passa por PCs possivelmente infectados, então o próprio Nomad pode virar alvo.

### Manifesto e impressão digital

O `nomad/manifesto.json` guarda o hash SHA-256 de **todos** os arquivos do Nomad. Ficam de fora só `pcs/`, `quarentena/` e `config/`, que mudam com o uso.

Ao iniciar, tudo é conferido. Se algo foi **alterado, adicionado ou removido**, o Nomad **não inicia** e mostra exatamente o que mudou.

A **impressão digital** é um código curto, como `3C81-24D3-2DDE-7933-AF64`, que resume o manifesto inteiro:

- **Anote-a fora do HD**, no papel ou no celular.
- Se um vírus alterar o Nomad *e* refizer o manifesto, a impressão digital muda, e você percebe ao rodar `/status`.

### Importador verificado

Cada arquivo de código só é carregado se o hash dele bater com o manifesto **no momento do carregamento**. O código executado é exatamente o que foi conferido. Assim, um arquivo trocado depois da verificação inicial também é barrado. O Python roda sem gravar `.pyc`, que poderiam substituir o código verdadeiro.

### Modelos grandes

Arquivos com mais de 256 MB têm o hash guardado em blocos de 16 MB. Na inicialização são conferidos o tamanho, o começo, o fim e blocos sorteados. O sorteio muda a cada vez, então um atacante não sabe onde mexer. Para conferir byte a byte, use `/verificar_completo`.

### Permissões NTFS (`/proteger`)

As pastas do Nomad ficam **somente leitura para todos**. Só `pcs/`, `quarentena/`, `assinaturas/` e `config/` continuam graváveis.

Só o dono dos arquivos, que é a sua conta no PC onde você copiou o Nomad, ou um administrador consegue desfazer isso. Em qualquer outro PC, um vírus comum não consegue alterar o Nomad.

### Raiz do HD

O Nomad cria uma *pasta* chamada `autorun.inf`, para impedir que um vírus crie o *arquivo* com esse nome. Ele também avisa se aparecerem na raiz atalhos `.lnk`, executáveis ou itens ocultos.

### Limite honesto

Um vírus rodando como **administrador** consegue alterar qualquer coisa. Contra isso, a defesa é a verificação de integridade somada à impressão digital anotada fora do HD.

### Consentimento e ID do PC

- **Consentimento:** na primeira vez em cada PC, o dono precisa digitar `CONCORDO`. Nas vezes seguintes, basta `S`. Tudo fica registrado em `pcs/<id>/consentimentos.jsonl`.
- **ID do PC:** cada computador recebe um ID estável, como `pc-1a2b3c4d5e6f7a8b`, calculado a partir do *MachineGuid* do Windows. O valor original não é gravado. Logs e relatórios ficam em `pcs/<id>/`.

### Comandos de manutenção

Estes comandos só podem ser acionados por você, nunca pela IA. Rode-os no Prompt de Comando, dentro da pasta do Nomad:

| Comando | O que faz |
|---|---|
| `iniciar_nomad.bat /status` | impressão digital, estado da proteção e ID do PC |
| `iniciar_nomad.bat /verificar_completo` | confere tudo byte a byte |
| `iniciar_nomad.bat /proteger` | aplica as permissões NTFS (só no HD externo) |
| `iniciar_nomad.bat /destravar` | remove as permissões, para atualizar o Nomad |

**Para atualizar o Nomad no HD:**

Use o Atualizar Nomad: ele libera o HD, atualiza e protege de novo sozinho. Anote a nova impressão digital que ele mostra no fim.

---

## Níveis de permissão

Toda ação que a IA propõe passa pelo **porteiro** (`nomad/porteiro.py`). Ele decide **em código**, nunca pelo que a IA diz, se a ação é:

| Nível | O que acontece |
|---|---|
| 🟢 **LIVRE** | Executa direto. Exemplos: ler, listar, varrer, criar arquivo novo no seu perfil. |
| 🟡 **CONFIRMAÇÃO** | Mostra **o quê, onde, por quê e o tempo estimado**, e espera você digitar `sim`. |
| 🔴 **BLOQUEADO** | Nunca executa, nem com confirmação. |

### Como o porteiro decide

O porteiro olha duas coisas:

- **o efeito da ação** (ler, criar, alterar, apagar…);
- **a zona do alvo**, calculada a partir do caminho **real**: ele segue links e junctions, desfaz disfarces e confere o volume do disco.

| Zona | Ler | Criar | Alterar / Apagar |
|---|---|---|---|
| HD do Nomad (código, logs, manifesto, quarentena) | 🟢 | 🔴 | 🔴 |
| Configuração privada do Nomad (`config/`) | 🔴 | 🔴 | 🔴 |
| Sistema: pasta do Windows, boot, EFI, raiz de unidade, pasta de perfil ou de programas *inteira* | 🟢 | 🔴 | 🔴 |
| Caminho que não pôde ser verificado | 🟡 | 🔴 | 🔴 |
| Rede | 🟡 | 🔴 | 🔴 |
| Conteúdo de Program Files / ProgramData / raiz do C: | 🟢 | 🟡 | 🟡 |
| Arquivos de outro usuário do Windows | 🟢 | 🟡 | 🟡 |
| Resto (seu perfil, outros discos) | 🟢 | 🟢 | 🟡 |

Além da tabela, valem estas regras:

- **Ação em massa:** mais de 20 itens (valor ajustável) exige digitar o número de itens. Apagar uma pasta conta tudo que está dentro. Mover ou renomear uma pasta conta 1.
- **Processos:** encerrar qualquer processo pede confirmação. Os essenciais do Windows, o Defender e o próprio Nomad são 🔴. Um processo *com nome* de sistema fora da pasta do Windows (disfarce) pode ser encerrado, com aviso.
- **Registro:** o Nomad só mexe em chaves específicas (ex.: Run). Qualquer outra chave é 🔴.
- **Malware dentro do System32:** o Nomad não move nem apaga nada ali. Ele encaminha a remoção para o próprio Windows Defender.
- **Antes de executar** qualquer ação aprovada, o porteiro verifica tudo de novo. Se algo mudou (arquivo trocado, pasta virou link, processo diferente), a execução para e pede nova confirmação.

### `nomad/regras.json`

Você pode editar este arquivo, mas ele **só consegue deixar o Nomad mais restrito**:

- subir o nível de uma ação;
- proteger pastas extras;
- proteger processos extras;
- ajustar o limite da ação em massa (de 1 a 100).

Os níveis escritos no código são sempre o mínimo. Se o arquivo tiver erro, o Nomad não inicia e diz o motivo.

---

## Estrutura

```
NOMAD/
├── modelo/normal, modelo/lite   ← modelos .gguf          (etapa 3)
├── motor/                       ← KoboldCpp/llama.cpp    (etapa 3)
├── python/                      ← Python portátil        (etapa 13)
├── ferramentas_externas/        ← Sysinternals, ClamAV…  (etapas 10–11)
├── assinaturas/                 ← bases ClamAV e YARA    (etapa 10)
├── pcs/                         ← dados de cada PC       (etapa 2)
├── quarentena/                  ←                        (etapa 6)
├── iniciar_nomad.bat            ← atalho de inicialização
├── verificar_pc.bat             ← verificador de compatibilidade
└── nomad/
    ├── inicio.py            ← ponto de entrada + importador verificado
    ├── main.py              ← interface do chat e comandos internos
    ├── banner.py            ← tela de abertura
    ├── sessao.py            ← estado da sessão e conteúdo do /status
    ├── preferencias.py      ← preferências por PC (versão, modo leigo/técnico)
    ├── chave_publica.py     ← chave pública que confere a assinatura do GitHub
    ├── distribuicao.py      ← marca da distribuição pública (a única desde a 7.9)
    ├── local.py             ← instalado ou portátil
    ├── atualizacao.py       ← /atualizar (pacote assinado, GitHub Releases, outro local)
    ├── edicoes.py           ← Nomad, nomad-L, nomad-0 e o menu de abertura
    ├── idioma.py            ← português e inglês
    ├── ed25519.py           ← assinatura digital das atualizações (Python puro)
    ├── fonte_oficial.json   ← repositório oficial do Nomad no GitHub (brunovrl08/nomad)
    ├── motor.py             ← liga e desliga o KoboldCpp
    ├── llm.py               ← conversa com o motor (só 127.0.0.1)
    ├── cerebro.py           ← ciclo de ferramentas e defesas contra prompt injection
    ├── prompts.py           ← prompts de sistema (Normal e Lite)
    ├── ferramentas/arquivos.py   ← listar, buscar, ler, hash, criar, mover, renomear, sobrescrever, apagar
    ├── ferramentas/lixeira.py    ← Lixeira do Windows (enviar e restaurar)
    ├── ferramentas/quarentena.py ← isolar, listar e restaurar
    ├── versoes.py           ← escolha Normal / Lite / Emergência
    ├── reparo.py            ← recupera arquivos faltando, conferindo o hash
    ├── registro.py          ← log de ações (JSONL por PC)
    ├── historico.py         ← histórico e /desfazer
    ├── compatibilidade.py   ← leitura do compatibilidade.json
    ├── desempenho.py        ← medição de velocidade do PC
    ├── modelos.json         ← modelos, motores e limites de hardware
    ├── integridade.py       ← manifesto, verificação e assinatura
    ├── protecao_hd.py       ← permissões NTFS, autorun, raiz do HD
    ├── identificacao.py     ← ID único de cada PC
    ├── consentimento.py     ← aviso e confirmação do dono do PC
    ├── terminal.py          ← cores e barra de progresso
    ├── manifesto.json       ← hashes de todos os arquivos (gerado pelo Nomad)
    ├── porteiro.py          ← decisão (núcleo de segurança)
    ├── catalogo.py          ← lista FIXA de ações que a IA pode propor
    ├── zonas.py             ← zonas e matriz efeito × zona
    ├── normalizacao.py      ← limpeza de caminhos e chaves de registro (só texto)
    ├── sistema_windows.py   ← resolução real no Windows (links, 8.3, subst, volumes)
    ├── sistema.py           ← contratos entre o porteiro e o sistema
    ├── regras.py            ← leitura do regras.json
    ├── regras.json
    └── testes/
```
