"""
Ponto de entrada do Nomad (chamado pelo iniciar_nomad.bat).

Este arquivo é a "raiz de confiança": é o primeiro código do Nomad a rodar,
então ele é mantido pequeno e faz o mínimo antes de verificar o resto.

1. Proíbe o Python de gravar arquivos .pyc (um .pyc plantado poderia ser
   executado no lugar do código verdadeiro).
2. Instala o IMPORTADOR VERIFICADO: todo módulo do pacote "nomad" só é
   carregado se o hash dos bytes lidos do disco bater com o manifesto, e o
   código executado é exatamente o dos bytes que foram conferidos. Assim, um
   arquivo trocado DEPOIS da verificação inicial também é barrado.
3. Verifica a integridade de todo o Nomad (integridade.py). Se algo mudou,
   o Nomad não inicia.
4. Confere a ASSINATURA DO AUTOR sobre o código (manifesto assinado). Se ela
   existe e não confere, o código foi adulterado: o Nomad não inicia. Se não
   existe, é uma versão não oficial: abre com um aviso em vermelho.
5. No modo portátil (HD), confere a raiz do HD. No app instalado, não.
6. Identifica o PC e pede o consentimento do dono.

O iniciar_nomad.bat roda o Python com -I (isolado: ignora variáveis de
ambiente do Python e não põe nenhuma pasta do Nomad no sys.path, então um
arquivo plantado como "json.py" não substitui o módulo verdadeiro) e -B.

Comandos (só o USUÁRIO aciona; nunca o LLM):
    iniciar_nomad.bat /status
    iniciar_nomad.bat /verificar_completo
    iniciar_nomad.bat /proteger            (só no modo portátil: permissões NTFS do HD)
    iniciar_nomad.bat /destravar           (só no modo portátil)

Sem comando: verifica tudo, pede o consentimento e mostra o MENU de edições
(Nomad, nomad-L e nomad-0).

Motor e modelo copiados de outra cópia (sem estar no manifesto) são aceitos
se o SHA-256 bater com a lista oficial de downloads (nomad/downloads.json):
o Nomad confere o arquivo inteiro uma vez e registra no manifesto.

Com --janela (iniciar_nomad.bat --janela; no app instalado, o atalho): o aplicativo do
Nomad (8.0, app.py). Se ele não abrir, a janela de chat antiga (janela.py; também com
--classica); se nem ela abrir, o Nomad continua no terminal.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import hashlib  # noqa: E402
import importlib.abc  # noqa: E402
import json  # noqa: E402
from importlib.machinery import ModuleSpec  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Mapping  # noqa: E402

RAIZ = Path(__file__).resolve().parent.parent
PACOTE = "nomad"
COMANDOS = ("/status", "/verificar_completo", "/proteger", "/destravar", "/ajuda")
COMANDOS_DE_MANUTENCAO = ("/destravar",)   # carrega o código sem verificar (para destravar um HD protegido)
FALTAS_TOLERADAS = ("motor", "modelo")       # baixados depois da instalação: faltar não impede de abrir


def _como_resolver(mostrar) -> None:
    """O que fazer quando o Nomad não pode abrir: depende do modo (instalado ou portátil)."""
    if (RAIZ / "instalacao.json").is_file():
        mostrar("• Use o programa Atualizar Nomad (menu Iniciar) para reparar, ou reinstale o Nomad")
        mostrar("  a partir da fonte oficial. Não use esta cópia enquanto isso.")
    else:
        mostrar("• Use o Atualizar Nomad (nomad\\atualizar.py) para reparar, ou copie o Nomad de novo a partir")
        mostrar("  da fonte oficial. Se foi você quem alterou o código, gere a cópia de novo com o construir.py.")


# ---------------------------------------------------------------------------
# Importador verificado
# ---------------------------------------------------------------------------
class ImportadorVerificado(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """Carrega o pacote do Nomad conferindo o hash de cada arquivo .py com o manifesto.

    hashes=None desliga a verificação (usado só para assinar um manifesto novo).
    """

    def __init__(self, raiz: Path, hashes: Mapping[str, str] | None, pacote: str = PACOTE) -> None:
        self.raiz = Path(raiz)
        self.hashes = hashes
        self.pacote = pacote

    def find_spec(self, nome, caminho=None, alvo=None):
        if nome != self.pacote and not nome.startswith(self.pacote + "."):
            return None
        partes = nome.split(".")
        if not all(p.isidentifier() for p in partes):
            raise ModuleNotFoundError(f"nome de módulo inválido: {nome}", name=nome)
        base = self.raiz.joinpath(*partes)
        pacote_init = base / "__init__.py"
        modulo = base.parent / (partes[-1] + ".py")
        if pacote_init.is_file():
            spec = ModuleSpec(nome, self, origin=str(pacote_init), is_package=True)
            spec.submodule_search_locations = [str(base)]
        elif modulo.is_file():
            spec = ModuleSpec(nome, self, origin=str(modulo))
        else:
            # Não deixa nenhum outro importador procurar código do Nomad em outro lugar.
            raise ModuleNotFoundError(f"módulo do Nomad não encontrado: {nome}", name=nome)
        spec.has_location = True
        return spec

    def create_module(self, spec):
        return None

    def exec_module(self, modulo) -> None:
        origem = Path(modulo.__spec__.origin)
        dados = origem.read_bytes()
        rel = origem.relative_to(self.raiz).as_posix()
        if self.hashes is not None:
            esperado = self.hashes.get(rel.casefold())
            if esperado is None:
                raise ImportError(f"{rel} não está no manifesto: o Nomad não carrega código desconhecido")
            if hashlib.sha256(dados).hexdigest() != esperado:
                raise ImportError(f"{rel} foi alterado depois da assinatura: o Nomad não vai carregá-lo")
        codigo = compile(dados, str(origem), "exec", dont_inherit=True)
        exec(codigo, modulo.__dict__)


def ler_hashes_do_manifesto(raiz: Path) -> tuple[dict[str, str] | None, str | None]:
    """Leitura mínima do manifesto (a validação completa é feita depois, em integridade.py)."""
    caminho = Path(raiz) / "nomad" / "manifesto.json"
    if not caminho.exists():
        return None, "ausente"
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
        arquivos = dados["arquivos"]
        hashes = {}
        for rel, info in arquivos.items():
            sha = info["sha256"]
            if not isinstance(rel, str) or not isinstance(sha, str):
                raise ValueError
            hashes[rel.casefold()] = sha
        return hashes, None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None, "inválido"


def instalar_importador(raiz: Path, hashes: Mapping[str, str] | None) -> ImportadorVerificado:
    for nome in [n for n in sys.modules if n == PACOTE or n.startswith(PACOTE + ".")]:
        del sys.modules[nome]
    imp = ImportadorVerificado(raiz, hashes)
    sys.meta_path.insert(0, imp)
    return imp


# ---------------------------------------------------------------------------
# Fluxo principal
# ---------------------------------------------------------------------------
def _ajuda(mostrar) -> None:
    mostrar("Uso: iniciar_nomad.bat [comando]")
    mostrar("  (sem comando)         verifica o Nomad, pede consentimento e abre o menu (Nomad, L ou 0)")
    mostrar("  /status               impressão digital, assinatura, modo e ID deste PC")
    mostrar("  /verificar_completo   confere TODOS os arquivos byte a byte (inclusive modelos)")
    mostrar("  --janela              abre o aplicativo do Nomad (sem comando)")
    mostrar("  --classica            abre a janela de chat antiga, sem o aplicativo")
    mostrar("  /proteger             aplica as permissões NTFS no HD (só no modo portátil)")
    mostrar("  /destravar            remove as permissões (só no modo portátil)")


def principal(argv: list[str], perguntar=input, mostrar=print) -> int:
    # --janela: abre a janela gráfica (o app usa pythonw, sem terminal). --terminal: o padrão.
    # --classica: a janela de chat antiga (sem o aplicativo da 8.0).
    na_janela = "--janela" in argv or "--classica" in argv
    classica = "--classica" in argv
    argv = [a for a in argv if a not in ("--janela", "--terminal", "--classica")]
    comando = argv[0].strip().lower() if argv else ""
    if comando and comando not in COMANDOS:
        mostrar(f"Comando desconhecido: {comando}")
        _ajuda(mostrar)
        return 2

    hashes, problema_manifesto = ler_hashes_do_manifesto(RAIZ)
    manutencao = comando in COMANDOS_DE_MANUTENCAO
    instalar_importador(RAIZ, None if (manutencao or hashes is None) else hashes)

    try:
        from nomad import terminal
        from nomad import integridade
    except ImportError as e:
        mostrar("")
        mostrar("O NOMAD NÃO VAI INICIAR: o próprio código de verificação foi alterado.")
        mostrar(f"Detalhe: {e}")
        _como_resolver(mostrar)
        return 1

    terminal.ativar()

    if na_janela and not comando:
        def fluxo(p, m) -> int:
            return _continuar(comando, hashes, problema_manifesto, p, m)
        codigo = None
        if not classica:
            # 8.0: o aplicativo (CustomTkinter). Sem ele, a janela de chat antiga; sem ela, o terminal.
            try:
                from nomad import app                  # também passa pelo importador verificado
                codigo = app.abrir(fluxo)
            except ImportError:
                codigo = None
        if codigo is None:
            try:
                from nomad import janela               # também passa pelo importador verificado
                codigo = janela.abrir(fluxo)
            except ImportError:
                codigo = None                          # janela.py alterada: o terminal mostra o problema
        if codigo is not None:
            return codigo
        console_novo = _garantir_console()
        terminal.ativar()
        mostrar("(A janela do Nomad não pôde abrir: ele continua aqui no terminal.)")
        try:
            return _continuar(comando, hashes, problema_manifesto, perguntar, mostrar)
        finally:
            if console_novo:
                try:
                    input("Aperte Enter para fechar.")
                except (EOFError, KeyboardInterrupt):
                    pass
    return _continuar(comando, hashes, problema_manifesto, perguntar, mostrar)


def _garantir_console() -> bool:
    """Com pythonw não há terminal: cria um, para o Nomad continuar funcionando. True se criou."""
    if sys.stdout is not None and sys.stdin is not None:
        return False
    if sys.platform != "win32":
        return False
    import ctypes
    if not ctypes.WinDLL("kernel32").AllocConsole():
        return False
    sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace")
    sys.stderr = sys.stdout
    sys.stdin = open("CONIN$", "r", encoding="utf-8", errors="replace")
    return True


def _escolher_idioma(pc, perguntar, mostrar) -> None:
    """Primeira abertura neste PC: português ou inglês (dá para mudar depois em Ajustes ou com /idioma)."""
    from nomad import idioma, ponte, preferencias
    ponte.descrever("Idioma  ·  Language", ["Em qual idioma o Nomad deve falar com você?",
                                           "Which language should Nomad use?",
                                           "Dá para mudar depois em Ajustes.  ·  You can change it later in Settings."])
    mostrar("")
    mostrar("Escolha o idioma do Nomad  /  Choose Nomad's language")
    mostrar("Você pode mudar depois em Ajustes ou com /idioma.  /  You can change it later in Settings or with /idioma.")
    try:
        resposta = perguntar("[1] Português  [2] English: ")
    except (EOFError, KeyboardInterrupt):
        resposta = ""
    escolha = "en" if resposta.strip().casefold() in ("2", "en", "english", "ingles", "inglês") else "pt"
    try:
        preferencias.gravar(pc.pasta, "idioma", escolha)
    except OSError:
        pass                                                         # vale só nesta abertura
    idioma.definir(escolha)


def _continuar(comando, hashes, problema_manifesto, perguntar, mostrar) -> int:
    """Tudo depois do importador verificado: o mesmo no terminal e na janela."""
    from nomad import integridade, terminal
    c = terminal.cor
    if not comando:
        # Tela de inicialização: "NOMAD 5.7" em letras grandes, antes de tudo.
        try:
            from nomad import VERSAO, banner
            banner.mostrar_inicial(VERSAO, mostrar)
        except ImportError:
            pass        # um banner.py alterado não impede o aviso de integridade logo abaixo
    if comando == "/ajuda":
        _ajuda(mostrar)
        return 0

    if comando in ("/proteger", "/destravar"):
        from nomad import local
        if local.instalado(RAIZ):
            mostrar(c("Este comando só existe no Nomad portátil (HD). No app instalado, a proteção vem do "
                      "manifesto assinado.", "amarelo"))
            return 2

    if comando == "/destravar":
        from nomad import protecao_hd
        try:
            return 0 if protecao_hd.remover_protecao(RAIZ, mostrar) else 1
        except protecao_hd.ErroProtecao as e:
            mostrar(c(f"Não foi possível: {e}", "vermelho"))
            return 1

    # --- daqui em diante, o manifesto precisa existir e ser válido ---------
    if hashes is None:
        mostrar(c("O NOMAD NÃO VAI INICIAR: o manifesto de integridade está "
                  f"{problema_manifesto}.", "vermelho"))
        mostrar("Sem ele não há como saber se os arquivos do Nomad foram alterados.")
        mostrar("Se você JÁ tinha um manifesto, a falta dele é suspeita: alguém pode ter apagado.")
        _como_resolver(mostrar)
        return 1
    try:
        manifesto = integridade.carregar_manifesto(RAIZ)
    except integridade.ErroIntegridade as e:
        mostrar(c(f"O NOMAD NÃO VAI INICIAR: manifesto inválido ({e}).", "vermelho"))
        return 1

    modo = "completo" if comando == "/verificar_completo" else "inicio"
    barra = terminal.BarraProgresso("Verificando o Nomad")
    resultado = integridade.verificar(RAIZ, manifesto, modo=modo, progresso=barra)
    barra.fim()
    if not resultado.ok and comando != "/verificar_completo" and _so_faltando(resultado):
        resultado = _oferecer_reparo(manifesto, resultado, perguntar, mostrar, c) or resultado
    manifesto, resultado = _aceitar_da_lista(manifesto, resultado, mostrar, c)
    resultado, faltando_extras = _tolerar_extras(resultado)
    if not resultado.ok:
        mostrar("")
        mostrar(c(f"⚠ O NOMAD NÃO VAI INICIAR: {len(resultado.problemas)} problema(s) de integridade.", "vermelho"))
        for linha in integridade.relatorio_problemas(resultado):
            mostrar(linha)
        mostrar("")
        mostrar("Risco: o Nomad pode ter sido modificado por um vírus. Usar o Nomad")
        mostrar("assim poderia executar código malicioso com acesso a todos os seus arquivos.")
        _como_resolver(mostrar)
        return 1

    from nomad import chave_publica
    if integridade.estado_assinatura(manifesto, chave_publica.CHAVE_PUBLICA_PACOTES) == "invalida":
        mostrar("")
        mostrar(c("⚠ O NOMAD NÃO VAI INICIAR: a assinatura do autor não confere com o código.", "vermelho"))
        mostrar("O código e o manifesto foram trocados juntos depois de assinados. Isso não acontece numa")
        mostrar("atualização normal: é sinal de adulteração. Reinstale o Nomad a partir da fonte oficial.")
        return 1

    from nomad import local, protecao_hd
    from nomad.identificacao import ErroIdentificacao, identificar_pc

    if local.instalado(RAIZ):
        alertas, estado = [], "nao_se_aplica"          # app instalado: sem NTFS nem raiz de unidade
    else:
        nomes_topo = {e.caminho.split("/")[0] for e in manifesto.arquivos.values()}
        alertas = protecao_hd.verificar_raiz_da_unidade(RAIZ, nomes_topo)
        estado = protecao_hd.estado_protecao(RAIZ)

    try:
        pc = identificar_pc(RAIZ / "pcs")
    except (ErroIdentificacao, OSError) as e:
        mostrar(c(f"Não foi possível preparar a pasta deste PC: {e}", "vermelho"))
        return 1

    from nomad import idioma, preferencias, sons
    idioma.definir(preferencias.ler(pc.pasta, "idioma"))
    sons.ligar(preferencias.ler(pc.pasta, "som") != "desligado")      # ligado por padrão
    if not comando and preferencias.ler(pc.pasta, "idioma") is None:
        _escolher_idioma(pc, perguntar, mostrar)                     # antes de tudo, na primeira vez neste PC

    if comando in ("/status", "/verificar_completo"):
        sessao = _montar_sessao(manifesto, resultado, pc, estado, alertas, mostrar, c, faltando_extras)
        if sessao is None:
            return 1
        mostrar("")
        for texto, cor in sessao.linhas_status():
            mostrar(c(texto, cor) if cor else texto)
        for a in alertas:
            mostrar(c(f"⚠ Raiz do HD: {a.caminho} — {a.motivo}", "vermelho" if a.gravidade == "alta" else "amarelo"))
        return 0

    if comando == "/proteger":
        try:
            return 0 if protecao_hd.aplicar_protecao(RAIZ, mostrar) else 1
        except protecao_hd.ErroProtecao as e:
            mostrar(c(f"Não foi possível proteger: {e}", "vermelho"))
            return 1

    # --- início normal: consentimento → compatibilidade/versão → banner → chat
    from nomad.consentimento import pedir_consentimento
    mostrar("")
    if not pedir_consentimento(pc, perguntar, mostrar, instalado=local.instalado(RAIZ)):
        mostrar(idioma.T("Tudo bem. O Nomad foi encerrado sem fazer nada neste computador.",
                         "All right. Nomad was closed without doing anything on this computer."))
        return 0
    mostrar("")
    sessao = _montar_sessao(manifesto, resultado, pc, estado, alertas, mostrar, c, faltando_extras)
    if sessao is None:
        return 1
    codigo = _menu_de_edicao(sessao, pc, perguntar, mostrar)
    if codigo is None:
        mostrar(idioma.T("Tudo bem. O Nomad foi encerrado.", "All right. Nomad was closed."))
        return 0
    from nomad import primeira_abertura
    primeira_abertura.oferecer(sessao, codigo, perguntar, mostrar)     # falta motor ou modelo? oferece baixar
    sessao.definir_edicao(codigo)
    from nomad.main import executar_chat
    return executar_chat(sessao, perguntar, mostrar)


def _menu_de_edicao(sessao, pc, perguntar, mostrar):
    """Menu Nomad / nomad-L / nomad-0. Devolve o código escolhido ou None."""
    from nomad import edicoes, idioma, preferencias

    def alternar_idioma() -> None:
        novo = "pt" if idioma.ingles() else "en"
        idioma.definir(novo)
        try:
            preferencias.gravar(pc.pasta, "idioma", novo)
        except OSError:
            pass

    rec = sessao.escolha.recomendacao
    codigo = edicoes.menu(rec.versao, " · ".join(rec.motivos), perguntar, mostrar,
                          alternar_idioma)
    return codigo



def _so_faltando(resultado) -> bool:
    return bool(resultado.problemas) and all(p.tipo == "removido" for p in resultado.problemas)


def _eh_extra(p) -> bool:
    return p.tipo == "removido" and p.caminho.split("/", 1)[0].casefold() in FALTAS_TOLERADAS


def _aceitar_da_lista(manifesto, resultado, mostrar, c):
    """Motor e modelo copiados de outra cópia (ADICIONADOS, fora do manifesto) entram se o tamanho e o SHA-256
    baterem com a lista oficial de downloads, que é parte do código verificado. Qualquer outro arquivo
    adicionado continua impedindo a abertura."""
    candidatos = [p for p in resultado.problemas
                  if p.tipo == "adicionado" and p.caminho.split("/", 1)[0].casefold() in FALTAS_TOLERADAS]
    if not candidatos:
        return manifesto, resultado
    try:
        from nomad import baixador, integridade, terminal
        lista = {i.destino.casefold(): i for i in baixador.carregar_lista(RAIZ).values()}
    except (ImportError, Exception):  # noqa: BLE001 — sem a lista, nada é aceito
        return manifesto, resultado
    entradas, aceitos = [], set()
    for p in candidatos:
        item = lista.get(p.caminho.casefold())
        arquivo = RAIZ / p.caminho
        try:
            if item is None or arquivo.is_symlink() or arquivo.stat().st_size != item.tamanho:
                continue
            barra = terminal.BarraProgresso("Conferindo " + p.caminho.rsplit("/", 1)[-1][:30])
            contador = integridade._Contador(item.tamanho, barra)
            tamanho, sha, blocos = integridade._calcular_hash(
                arquivo, item.tamanho > integridade.LIMITE_ARQUIVO_GRANDE, integridade.TAMANHO_BLOCO, contador)
            barra.fim()
        except OSError:
            continue
        if (tamanho, sha) == (item.tamanho, item.sha256):
            entradas.append(integridade.Entrada(p.caminho, tamanho, sha, blocos))
            aceitos.add(p.caminho.casefold())
    if not entradas:
        return manifesto, resultado
    try:
        manifesto = baixador.registrar(RAIZ, manifesto, entradas)
    except integridade.ErroIntegridade as e:
        mostrar(c(f"Motor/modelo conferidos, mas o manifesto não pôde ser atualizado: {e}", "amarelo"))
        return manifesto, resultado
    mostrar(c(f"✓ {len(entradas)} arquivo(s) de motor/modelo conferido(s) com a lista oficial e aceito(s).", "verde"))
    from dataclasses import replace
    resto = tuple(p for p in resultado.problemas if p.caminho.casefold() not in aceitos)
    return manifesto, replace(resultado, ok=not resto, problemas=resto)


def _tolerar_extras(resultado):
    """Motor e modelos que ainda não foram baixados não impedem de abrir: o Nomad abre sem IA (nomad-0)
    e avisa. Arquivos ALTERADOS ou ADICIONADOS continuam impedindo, sempre."""
    if resultado.ok or not all(_eh_extra(p) for p in resultado.problemas):
        return resultado, ()
    from dataclasses import replace
    faltando = tuple(p.caminho for p in resultado.problemas)
    return replace(resultado, ok=True, problemas=()), faltando


def _oferecer_reparo(manifesto, resultado, perguntar, mostrar, c):
    """Só faltam arquivos (nada alterado nem adicionado): oferece baixá-los da pasta oficial.

    Cada arquivo baixado só entra no HD se o tamanho e o SHA-256 baterem com o MANIFESTO deste HD,
    então o resultado é exatamente o Nomad que foi assinado aqui. Devolve a nova verificação (ou None).
    """
    try:
        from nomad import atualizacao, chave_publica, local, protecao_hd, reparo, terminal
        from nomad.idioma import sim
    except ImportError:
        return None          # o próprio código de reparo sumiu: segue para o aviso de integridade
    faltam = [p.caminho for p in resultado.problemas]
    mostrar("")
    mostrar(c(f"Faltam {len(faltam)} arquivo(s) do Nomad:", "amarelo"))
    for rel in faltam[:15]:
        mostrar(f"  • {rel}")
    fonte = atualizacao.fonte_oficial(RAIZ)
    if fonte is None:
        return None
    try:
        if not sim(perguntar(f"Baixar da versão oficial no GitHub ({fonte.texto}, requer internet)? Cada arquivo é "
                             "conferido com o manifesto deste Nomad. [S/N] ")):
            return None
    except (EOFError, KeyboardInterrupt):
        return None
    esperados = reparo.esperados_do_manifesto(manifesto, faltam)
    try:
        todos = atualizacao.listar_versoes(fonte)
        item = atualizacao.escolher_mais_nova(todos, True)
        if item is None:
            mostrar(c("A fonte oficial ainda não tem nenhuma versão publicada.", "amarelo"))
            return None
        itens = atualizacao.da_mesma_versao(todos, item)
        dados = atualizacao.baixar_arquivo(item.url)
        aberto = atualizacao.abrir(dados, chave_publica.CHAVE_PUBLICA_PACOTES)
        if not aberto.oficial:
            mostrar(c("O arquivo da fonte oficial NÃO tem a assinatura oficial. Nada foi baixado.", "vermelho"))
            return None
    except atualizacao.ErroAtualizacao as e:
        mostrar(c(f"Não foi possível baixar: {e}", "vermelho"))
        return None
    estado = "nao_se_aplica" if local.instalado(RAIZ) else protecao_hd.estado_protecao(RAIZ)
    protegido = estado in ("ativa", "parcial")
    try:
        if protegido and not protecao_hd.remover_protecao(RAIZ, mostrar):
            mostrar(c("Não foi possível liberar o HD para gravação.", "vermelho"))
            return None
        r = reparo.recuperar(RAIZ, esperados, aberto.conteudo, itens, lambda t, cor=None: mostrar(c(t, cor) if cor else t),
                             barra=lambda nome: terminal.BarraProgresso(nome[:30]))
    except protecao_hd.ErroProtecao as e:
        mostrar(c(f"Não foi possível liberar o HD: {e}", "vermelho"))
        return None
    finally:
        if protegido:
            try:
                protecao_hd.aplicar_protecao(RAIZ, mostrar,
                                             permitir_disco_do_sistema=protecao_hd.esta_no_disco_do_sistema(RAIZ))
            except protecao_hd.ErroProtecao:
                pass
    for rel in r.recuperados:
        mostrar(c(f"  [✓] recuperado: {rel}", "verde"))
    for rel, motivo in r.falhas:
        mostrar(c(f"  [✗] não recuperado: {rel} — {motivo}", "vermelho"))
    barra = terminal.BarraProgresso("Verificando o Nomad")
    novo = integridade_verificar(manifesto, barra)
    barra.fim()
    if novo.ok:
        mostrar(c("✓ Tudo recuperado. O Nomad vai continuar.", "verde"))
    return novo


def integridade_verificar(manifesto, barra):
    from nomad import integridade
    return integridade.verificar(RAIZ, manifesto, modo="inicio", progresso=barra)


def _montar_sessao(manifesto, resultado, pc, estado, alertas, mostrar, c, faltando_extras=()):
    """Compatibilidade → versão → desempenho. None se o modelos.json for inválido."""
    from nomad import regras, sessao, versoes
    try:
        s = sessao.montar(RAIZ, manifesto, resultado, pc, estado, alertas, mostrar)
        s.faltando_extras = tuple(faltando_extras)
        return s
    except versoes.ErroConfig as e:
        mostrar(c(f"O NOMAD NÃO VAI INICIAR: nomad/modelos.json inválido ({e}).", "vermelho"))
        return None
    except regras.ErroRegras as e:
        mostrar(c(f"O NOMAD NÃO VAI INICIAR: nomad/regras.json inválido ({e}).", "vermelho"))
        return None


if __name__ == "__main__":
    try:
        sys.exit(principal(sys.argv[1:]))
    except KeyboardInterrupt:
        print("\nEncerrado.")
        sys.exit(130)
