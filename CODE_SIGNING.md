# Code signing policy

**Status:** o Nomad está se inscrevendo no programa de código aberto da SignPath Foundation. Enquanto a inscrição não é aprovada, o `NomadSetup.exe` sai **sem** assinatura de código.

Depois da aprovação, os instaladores do Windows terão: Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).

## O que é assinado

- `NomadSetup.exe` (o instalador), anexado às [Releases](https://github.com/brunovrl08/nomad/releases).
- Só arquivos montados pelo GitHub Actions deste repositório público, a partir do código que está nele (`.github/workflows/publicar.yml`). Nada é assinado fora dele.
- Componentes de terceiros que vão dentro do instalador (o Python portátil de python.org, que já vem assinado pela Python Software Foundation, e as bibliotecas em `NOMAD/nomad/_libs`) não são apresentados como código do Nomad.

## Papéis

| Papel | Quem |
|---|---|
| Autor (committer) | [brunovrl08](https://github.com/brunovrl08) |
| Revisor (reviewer) | [brunovrl08](https://github.com/brunovrl08): toda mudança de outras pessoas entra só por pull request revisado |
| Aprovador (approver) | [brunovrl08](https://github.com/brunovrl08): cada pedido de assinatura é aprovado à mão, no ambiente `assinatura` do GitHub |

Todos os membros usam autenticação de dois fatores (2FA) no GitHub e na SignPath.

## Privacidade

O Nomad não tem telemetria e não envia dados do usuário para ninguém. Ele só usa a internet quando o usuário pede ou confirma:

- na primeira abertura e no `/baixar`: baixa o motor de IA (GitHub, projeto KoboldCpp) e o modelo de IA (Hugging Face), conferindo o SHA-256 de cada arquivo;
- no `/atualizar` e no programa Atualizar Nomad: procura versões novas nas Releases deste repositório;
- no futuro, na consulta ao VirusTotal: envia só o hash do arquivo, e o arquivo inteiro apenas com confirmação explícita.

## O que o Nomad faz no sistema

O Nomad é um assistente de segurança **defensiva** e de arquivos. Toda ação que muda o PC passa pelo porteiro do Nomad e pede confirmação do usuário antes. Ele não executa arquivos suspeitos e não procura nem explora vulnerabilidades de outros sistemas.

O instalador instala só para o usuário atual, em `%LOCALAPPDATA%\Nomad`, sem administrador. Para desinstalar: **Configurações → Aplicativos → Nomad → Desinstalar**. A desinstalação pergunta se apaga também os dados do Nomad.
