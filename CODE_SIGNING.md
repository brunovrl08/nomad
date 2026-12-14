# Code signing policy

**Status:** Nomad is applying to the SignPath Foundation open source program. Until the application is approved, `NomadSetup.exe` is published **without** a code signing certificate.

Once approved: Free code signing provided by [SignPath.io](https://signpath.io), certificate by [SignPath Foundation](https://signpath.org).

## What is signed

- `NomadSetup.exe` (the Windows installer), attached to [GitHub Releases](https://github.com/brunovrl08/nomad/releases).
- Only files built by GitHub Actions in this public repository, from the source code in it (`.github/workflows/publicar.yml`). Nothing is signed outside of it.
- Third-party components bundled in the installer (the embeddable Python from python.org, already signed by the Python Software Foundation, and the open source libraries in `NOMAD/nomad/_libs`) are not presented as Nomad code.

## Team roles

| Role | Member |
|---|---|
| Author (committer) | [brunovrl08](https://github.com/brunovrl08) |
| Reviewer | [brunovrl08](https://github.com/brunovrl08): changes from other people only enter through reviewed pull requests |
| Approver | [brunovrl08](https://github.com/brunovrl08): every signing request is approved manually in the protected `assinatura` GitHub environment |

All team members use multi-factor authentication on GitHub and SignPath.

## Privacy policy

This program will not transfer any information to other networked systems unless specifically requested by the user or the person installing or operating it. Nomad has no telemetry. It only uses the internet when the user asks for or confirms it:

- on first run and with `/baixar`: downloads the AI engine (KoboldCpp, from GitHub) and the AI model (from Hugging Face), checking the SHA-256 of every file;
- with `/atualizar` and the "Atualizar Nomad" program: checks this repository's GitHub Releases for new versions;
- in the future, the VirusTotal lookup: sends only the file hash, and the whole file only with explicit confirmation.

## What Nomad does on the system

Nomad is a **defensive** security and file management assistant. Every action that changes the PC goes through Nomad's gatekeeper and asks for the user's confirmation first. It never executes suspicious files and does not look for or exploit vulnerabilities in other systems.

The installer installs for the current user only, in `%LOCALAPPDATA%\Nomad`, without administrator rights. To uninstall: **Settings → Apps → Nomad → Uninstall**. Uninstalling asks whether Nomad's data should also be deleted.

---

# Política de assinatura de código (português)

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
