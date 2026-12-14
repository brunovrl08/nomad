"""
Atualizar Nomad: o programa separado de atualização (Etapa D).

    python -I -B -X utf8 nomad\\atualizar.py            (janela)
    python -I -B -X utf8 nomad\\atualizar.py --terminal (sem janela)

Na Etapa E ele vira o AtualizarNomad.exe assinado, com atalho no menu Iniciar.

Funciona mesmo com o Nomad quebrado: não passa pelo inicio.py nem pelo chat.
Usa só o necessário (download, assinatura, manifesto, lista de downloads e a
janela). Antes de oferecer qualquer coisa, confere o Nomad:
- tudo certo → todas as opções;
- arquivos FALTANDO → recomenda [5] Reparar;
- arquivos ALTERADOS, manifesto ausente ou assinatura inválida → só a versão
  oficial [1] (reinstala mesmo que seja a mesma versão) ou a anterior [4].
Se os arquivos do próprio atualizador foram alterados, ele avisa e para:
nesse caso, reinstale o Nomad pelo instalador oficial.
"""
from __future__ import annotations

import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

# Arquivos de que o atualizador depende: se algum foi alterado, ele não confia em si mesmo.
DO_ATUALIZADOR = frozenset(f"nomad/{n}" for n in (
    "__init__.py", "atualizar.py", "atualizador.py", "atualizacao.py", "integridade.py", "ed25519.py",
    "chave_publica.py", "reparo.py", "baixador.py", "fonte_oficial.json", "downloads.json", "terminal.py",
    "idioma.py", "protecao_hd.py", "distribuicao.py", "ponte.py", "edicoes.py"))


def principal(argv: list[str]) -> int:
    if str(RAIZ) not in sys.path:
        sys.path.insert(0, str(RAIZ))
    from nomad import terminal
    terminal.ativar()
    if "--terminal" not in argv:
        _identidade_no_windows()
        try:
            from nomad import janela
            codigo = janela.abrir(fluxo, comandos=False)
        except ImportError:
            codigo = None
        if codigo is not None:
            return codigo
    return fluxo(input, print)


def _identidade_no_windows() -> None:
    """Barra de tarefas: ícone e nome do atalho "Atualizar Nomad", não os do Python (o mesmo id do nomad.iss)."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p("brunovrl08.Nomad.Atualizar"))
    except Exception:  # noqa: BLE001
        pass


def fluxo(perguntar, mostrar) -> int:
    from nomad import NOME, VERSAO, atualizacao, atualizador, idioma, integridade, preferencias, reparo, terminal
    from nomad.idioma import T
    c = terminal.cor

    pc_id = "sem_id"
    try:
        from nomad.identificacao import identificar_pc
        pc = identificar_pc(RAIZ / "pcs")
        pc_id = pc.id
        idioma.definir(preferencias.ler(pc.pasta, "idioma"))
    except Exception:  # noqa: BLE001 — sem a pasta do PC, o atualizador funciona do mesmo jeito
        pass

    mostrar(c("ATUALIZAR NOMAD", "ciano"))
    mostrar(c("Created by: brunovrl08", "cinza"))
    mostrar("")
    try:
        versao = atualizacao.versao_instalada(RAIZ)
    except atualizacao.ErroAtualizacao:
        versao = VERSAO

    manifesto, faltando, danificado, estado = None, (), [], "ausente"
    try:
        manifesto = integridade.carregar_manifesto(RAIZ)
    except integridade.ErroIntegridade as e:
        mostrar(c(T(f"Manifesto: {e}", f"Manifest: {e}"), "vermelho"))
        danificado.append(integridade.REL_MANIFESTO)
    if manifesto is not None:
        barra = terminal.BarraProgresso(T("Conferindo o Nomad", "Checking Nomad"))
        resultado = integridade.verificar(RAIZ, manifesto, modo="inicio", progresso=barra)
        barra.fim()
        removidos = [p.caminho for p in resultado.problemas if p.tipo == "removido"]
        danificado += [p.caminho for p in resultado.problemas if p.tipo != "removido"]
        faltando = tuple(reparo.esperados_do_manifesto(manifesto, removidos))
        from nomad import chave_publica
        estado = integridade.estado_assinatura(manifesto, chave_publica.CHAVE_PUBLICA_PACOTES)
        if estado == "invalida":
            danificado.append(integridade.REL_MANIFESTO)

    from nomad import ponte
    janela = ponte.atual()
    if janela is not None:
        janela.fonte_estado = lambda: {"edicao": T("Atualizar Nomad", "Update Nomad"), "cor": "ciano",
                                       "oficial": estado == "oficial", "versao": versao}

    rotulo = {"oficial": c(T("OFICIAL", "OFFICIAL"), "verde"),
              "invalida": c(T("ASSINATURA INVÁLIDA", "INVALID SIGNATURE"), "vermelho")}.get(
        estado, c(T("NÃO OFICIAL", "UNOFFICIAL"), "vermelho"))
    mostrar(f"{NOME} {versao} · {rotulo}  ({RAIZ})")
    if not danificado and not faltando:
        mostrar(c(T("✓ Arquivos do Nomad conferidos: tudo certo.", "✓ Nomad files checked: all good."), "verde"))
    for rel in danificado[:10]:
        mostrar(c(T(f"  ✗ alterado ou a mais: {rel}", f"  ✗ changed or extra: {rel}"), "vermelho"))
    if faltando:
        mostrar(c(T(f"  Faltam {len(faltando)} arquivo(s).", f"  {len(faltando)} file(s) missing."), "amarelo"))

    proprios = sorted(set(danificado) & DO_ATUALIZADOR - {integridade.REL_MANIFESTO})
    if proprios:
        mostrar("")
        mostrar(c(T("O PRÓPRIO ATUALIZADOR FOI ALTERADO: ", "THE UPDATER ITSELF WAS CHANGED: ")
                  + ", ".join(proprios), "vermelho"))
        mostrar(T("Ele não é confiável para consertar o Nomad. Reinstale o Nomad pelo instalador oficial "
                  "(GitHub Releases de brunovrl08/nomad).",
                  "It cannot be trusted to fix Nomad. Reinstall Nomad with the official installer "
                  "(GitHub Releases of brunovrl08/nomad)."))
        return 1

    mostrar("")
    protecao = None
    try:
        from nomad import local, protecao_hd
        if not local.instalado(RAIZ):
            protecao = protecao_hd.estado_protecao(RAIZ)
    except Exception:  # noqa: BLE001
        pass
    a = atualizador.Atualizador(RAIZ, perguntar, mostrar, pc_id=pc_id, manifesto=manifesto, protecao=protecao,
                                versao=versao, faltando=faltando, danificado=tuple(danificado))
    a.menu()
    mostrar("")
    mostrar(c(T("Pronto. Você pode fechar o Atualizar Nomad.", "Done. You can close Update Nomad."), "cinza"))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(principal(sys.argv[1:]))
    except KeyboardInterrupt:
        print("\nEncerrado.")
        sys.exit(130)
