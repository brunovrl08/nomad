"""
Atualizar Nomad (Etapa D): o mesmo código para o /atualizar do chat e para o
programa separado Atualizar Nomad (nomad/atualizar.py).

Menu:
  [1] Versão oficial (recomendada): a mais nova dos Releases do GitHub; só
      aceita pacote com a assinatura do GitHub. Sem senha, para qualquer pessoa.
  [2] Outro link ou arquivo: link do GitHub de outra pessoa ou arquivo
      .nomad/.zip do PC. Sem a assinatura oficial, é NÃO OFICIAL: qualquer
      pessoa pode instalar, depois de um aviso forte e de digitar NAO OFICIAL.
  [3] Outra instalação: atualiza outra cópia do Nomad (outra pasta ou HD).
  [4] Voltar à versão anterior: usa o backup guardado a cada atualização.
  [5] Reparar: baixa de novo o que estiver faltando (código pelo pacote
      oficial; motor e modelo pela lista oficial de downloads).

Regras: só HTTPS e só endereços permitidos; recusa versão igual ou mais antiga
(a não ser para reinstalar a oficial num Nomad danificado, ou no "Voltar");
confere que o arquivo é um Nomad desde os primeiros bytes; faz backup e desfaz
tudo se algo falhar. Depois de uma atualização oficial, o Nomad continua
OFICIAL; depois de uma não oficial, fica NÃO OFICIAL.

Este módulo não depende do chat (main.py), da sessão nem do inicio.py: por isso
o programa Atualizar Nomad abre mesmo quando o Nomad está quebrado.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import VERSAO, atualizacao, baixador, chave_publica, distribuicao, integridade, protecao_hd, reparo, terminal
from .idioma import T, sim

FECHAR = "fechar"          # o Nomad que está aberto foi trocado: precisa fechar e abrir de novo
MANTIDOS_DO_BACKUP = ("_em_uso",)


@dataclass(frozen=True)
class Destino:
    """Onde a atualização vai ser aplicada."""
    raiz: Path
    versao: str
    local: bool                    # True = este Nomad (o que está aberto)
    manifesto: object = None       # manifesto do destino (None = ausente ou ilegível)
    faltando: tuple = ()           # arquivos do manifesto que sumiram (reparo.Esperado)
    danificado: tuple = ()         # arquivos ALTERADOS ou ADICIONADOS (só uma versão oficial conserta)


class Atualizador:
    def __init__(self, raiz: Path, perguntar: Callable[[str], str], mostrar: Callable[[str], None], *,
                 pc_id: str, manifesto=None, protecao: str | None = None, versao: str = VERSAO,
                 faltando: tuple = (), danificado: tuple = ()) -> None:
        self.raiz = Path(raiz)
        self._perguntar = perguntar
        self._mostrar = mostrar
        self.pc_id = pc_id
        self.protecao = protecao
        self.aqui = Destino(self.raiz, versao, True, manifesto, tuple(faltando), tuple(danificado))

    # ------------------------------------------------------------ e/s --
    def escrever(self, texto: str = "", cor: str | None = None) -> None:
        self._mostrar(terminal.cor(texto, cor) if cor else texto)

    def perguntar(self, rotulo: str) -> str:
        try:
            return self._perguntar(rotulo)
        except (EOFError, KeyboardInterrupt):
            return ""

    # ----------------------------------------------------------- menu --
    def menu(self, origem: str = "") -> str | None:
        """Devolve FECHAR quando este Nomad foi trocado (precisa abrir de novo)."""
        origem = origem.strip().strip('"')
        if origem:                                    # /atualizar <link ou arquivo>: direto, neste Nomad
            return self.atualizar(self.aqui, origem)
        if self.aqui.danificado:
            self.escrever(T(f"Este Nomad tem {len(self.aqui.danificado)} arquivo(s) alterado(s) ou a mais. Só a "
                            "versão oficial [1] ou a versão anterior [4] consertam isso.",
                            f"This Nomad has {len(self.aqui.danificado)} changed or extra file(s). Only the "
                            "official version [1] or the previous version [4] can fix that."), "amarelo")
        elif self.aqui.faltando:
            self.escrever(T(f"Faltam {len(self.aqui.faltando)} arquivo(s) neste Nomad: use [5] Reparar.",
                            f"{len(self.aqui.faltando)} file(s) missing in this Nomad: use [5] Repair."), "amarelo")
        resposta = self.perguntar(T("O que fazer? [1] Versão oficial  [2] Outro link ou arquivo  [3] Outra instalação"
                                    "  [4] Voltar à versão anterior  [5] Reparar  (Enter cancela): ",
                                    "What to do? [1] Official version  [2] Other link or file  [3] Another "
                                    "installation  [4] Go back to the previous version  [5] Repair  (Enter cancels): "))
        resposta = resposta.strip().lower()
        if resposta == "1":
            return self.oficial(self.aqui)
        if resposta == "2":
            return self.outro(self.aqui)
        if resposta == "3":
            destino = self._outra_instalacao()
            if destino is None:
                return None
            r = self.perguntar(T("Instalar nela: [1] Versão oficial  [2] Outro link ou arquivo  (Enter cancela): ",
                                 "Install there: [1] Official version  [2] Other link or file  (Enter cancels): "))
            r = r.strip()
            return self.oficial(destino) if r == "1" else self.outro(destino) if r == "2" else self._cancelado()
        if resposta == "4":
            return self.voltar(self.aqui)
        if resposta == "5":
            return self.reparar(self.aqui)
        return self._cancelado()

    def _cancelado(self) -> None:
        self.escrever(T("Nada foi feito.", "Nothing was done."))
        return None

    # --------------------------------------------------- [1] oficial --
    def oficial(self, destino: Destino) -> str | None:
        fonte = atualizacao.fonte_oficial(self.raiz)
        if fonte is None:
            self.escrever(T("A fonte oficial não está configurada nesta cópia do Nomad (nomad/fonte_oficial.json). "
                            "Nada foi feito.", "The official source is not set in this copy of Nomad "
                            "(nomad/fonte_oficial.json). Nothing was done."), "amarelo")
            return None
        if not sim(self.perguntar(T("Baixar a versão OFICIAL do Nomad do GitHub (requer internet)? [S/N] ",
                                    "Download the OFFICIAL Nomad version from GitHub (requires internet)? [Y/N] "))):
            return self._cancelado()
        self.escrever(T(f"Origem: versão oficial do Nomad no GitHub ({fonte.texto}).",
                        f"Source: official Nomad version on GitHub ({fonte.texto})."), "cinza")
        return self.atualizar(destino, fonte.texto, do_link_oficial=True)

    # ------------------------------------------------- [2] outro link --
    def outro(self, destino: Destino) -> str | None:
        origem = self.perguntar(T("Link do GitHub ou caminho completo do arquivo .nomad/.zip (Enter cancela): ",
                                  "GitHub link or full path of the .nomad/.zip file (Enter cancels): "))
        origem = origem.strip().strip('"')
        if not origem:
            return self._cancelado()
        return self.atualizar(destino, origem)

    def aviso_nao_oficial(self) -> None:
        for linha in (T("ATENÇÃO: VERSÃO NÃO OFICIAL.", "WARNING: UNOFFICIAL VERSION."),
                      T("Ela não foi criada nem assinada pelo autor do Nomad (brunovrl08).",
                        "It was not created or signed by the author of Nomad (brunovrl08)."),
                      T("Pode ter sido alterada para remover as proteções, espionar ou apagar arquivos.",
                        "It may have been changed to remove protections, spy or delete files."),
                      T("Só continue se você confia totalmente em quem enviou.",
                        "Only continue if you fully trust whoever sent it.")):
            self.escrever(terminal.estilo(linha, "negrito", "italico", "vermelho"))

    # ------------------------------------------- [3] outra instalação --
    def _outra_instalacao(self) -> Destino | None:
        caminho = self.perguntar(T("Caminho da pasta do Nomad a atualizar (ex.: E:\\NOMAD): ",
                                   "Path of the Nomad folder to update (e.g. E:\\NOMAD): "))
        try:
            raiz = atualizacao.localizar_nomad(caminho)
        except atualizacao.ErroAtualizacao as erro:
            self.escrever(T("Não foi possível: ", "Could not do it: ") + str(erro), "vermelho")
            return None
        try:
            if raiz.samefile(self.raiz):
                self.escrever(T("Essa é esta mesma instalação.", "That is this same installation."), "cinza")
                return self.aqui
        except OSError:
            pass
        # A cópia de destino precisa estar íntegra: o manifesto dela vai ser refeito no fim,
        # e um arquivo adulterado (motor, Python...) seria "aprovado" junto. Arquivos só FALTANDO
        # são aceitos: eles são baixados de novo, conferindo o hash.
        try:
            manifesto = integridade.carregar_manifesto(raiz)
            barra = terminal.BarraProgresso(T("Verificando o Nomad de destino", "Checking the target Nomad"))
            resultado = integridade.verificar(raiz, manifesto, modo="inicio", progresso=barra)
            barra.fim()
            versao = atualizacao.versao_instalada(raiz)
        except (integridade.ErroIntegridade, atualizacao.ErroAtualizacao) as erro:
            self.escrever(T(f"O Nomad em {raiz} não pode ser atualizado daqui: {erro}",
                            f"The Nomad in {raiz} cannot be updated from here: {erro}"), "vermelho")
            return None
        removidos = [p.caminho for p in resultado.problemas if p.tipo == "removido"]
        if len(removidos) != len(resultado.problemas):
            self.escrever(T(f"O Nomad em {raiz} falhou na verificação de integridade "
                            f"({len(resultado.problemas)} problema(s)). Nada foi feito.",
                            f"The Nomad in {raiz} failed the integrity check "
                            f"({len(resultado.problemas)} problem(s)). Nothing was done."), "vermelho")
            for linha in integridade.relatorio_problemas(resultado)[:10]:
                self.escrever(linha, "vermelho")
            self.escrever(T("Abra o Atualizar Nomad daquela cópia e repare por lá (ou instale de novo).",
                            "Open that copy's Atualizar Nomad and repair it there (or reinstall)."), "amarelo")
            return None
        faltando = tuple(reparo.esperados_do_manifesto(manifesto, removidos))
        self.escrever(T(f"Destino: {raiz} · versão {versao} · íntegro", f"Target: {raiz} · version {versao} · intact")
                      + (T(f" (faltam {len(faltando)} arquivo(s))", f" ({len(faltando)} file(s) missing)")
                         if faltando else ""), "verde" if not faltando else "amarelo")
        return Destino(raiz, versao, False, manifesto, faltando)

    # ------------------------------------------------ atualizar (1/2/3) --
    def _obter_pacote(self, origem: str, so_pacotes: bool) -> tuple[bytes, list | None]:
        """Lê (arquivo .nomad/.zip do PC) ou baixa do GitHub (repositório: a versão mais nova; ou o link
        direto de um arquivo de Release). Devolve (bytes, arquivos da mesma Release ou None)."""
        local = Path(origem)
        if local.is_absolute():
            if not local.is_file() or local.suffix.lower() not in (".nomad", ".zip"):
                raise atualizacao.ErroAtualizacao(T("o arquivo não existe ou não é .nomad/.zip",
                                                    "the file does not exist or is not .nomad/.zip"))
            if local.stat().st_size > atualizacao.TAMANHO_MAXIMO_PACOTE:
                raise atualizacao.ErroAtualizacao(T("arquivo grande demais para ser o Nomad",
                                                    "file too large to be Nomad"))
            return local.read_bytes(), None
        alvo = atualizacao.ler_alvo(origem)
        itens = None
        url = alvo.url_arquivo
        if url is None:
            self.escrever(T(f"Procurando a versão mais nova em {alvo.fonte.texto}...",
                            f"Looking for the newest version in {alvo.fonte.texto}..."), "cinza")
            todos = atualizacao.listar_versoes(alvo.fonte)
            item = atualizacao.escolher_mais_nova(todos, so_pacotes)
            if item is None:
                raise atualizacao.ErroNaoENomad(
                    T("o repositório não tem nenhuma versão do Nomad publicada (arquivos NOMAD_<versão>",
                      "the repository has no published Nomad version (files NOMAD_<version>")
                    + (".nomad" if so_pacotes else T(".nomad ou .zip", ".nomad or .zip")) + T(" nas Releases).",
                                                                                         " in Releases)."))
            self.escrever(T("Versão mais nova: ", "Newest version: ") + f"{item.versao} ({item.nome})")
            itens, url = atualizacao.da_mesma_versao(todos, item), item.url
        barra = terminal.BarraProgresso(T("Baixando", "Downloading"))
        try:
            return atualizacao.baixar_arquivo(url, barra), itens
        finally:
            barra.fim()

    def atualizar(self, destino: Destino, origem: str, do_link_oficial: bool | None = None) -> str | None:
        oficial = atualizacao.fonte_oficial(self.raiz)
        if do_link_oficial is None:
            try:
                do_link_oficial = (not Path(origem).is_absolute()
                                   and atualizacao.ler_alvo(origem).fonte.mesma(oficial))
            except atualizacao.ErroAtualizacao:
                do_link_oficial = False
        try:
            dados, itens_pasta = self._obter_pacote(origem, so_pacotes=do_link_oficial)
            aberto = atualizacao.abrir(dados, chave_publica.CHAVE_PUBLICA_PACOTES)
        except atualizacao.ErroNaoENomad as erro:
            self.escrever(terminal.estilo(T("NADA FOI INSTALADO: ", "NOTHING WAS INSTALLED: "), "negrito", "vermelho")
                          + str(erro))
            return None
        except (atualizacao.ErroAtualizacao, OSError) as erro:
            self.escrever(T("Não foi possível atualizar: ", "Could not update: ") + str(erro), "vermelho")
            return None
        conteudo = aberto.conteudo
        if do_link_oficial and not aberto.oficial:
            self.escrever(terminal.estilo(T("NADA FOI INSTALADO: o arquivo do link oficial NÃO tem a assinatura "
                                            "oficial.", "NOTHING WAS INSTALLED: the file at the official link does "
                                            "NOT have the official signature."), "negrito", "vermelho"))
            self.escrever(T("Ele pode ter sido trocado por outra pessoa (conta do GitHub invadida?). "
                            "Não use esse arquivo e avise o autor do Nomad.",
                            "It may have been replaced by someone else (hacked GitHub account?). "
                            "Do not use this file and tell the author of Nomad."), "vermelho")
            return None
        if destino.danificado and not aberto.oficial:
            self.escrever(T("Este Nomad tem arquivos alterados: só a versão OFICIAL pode consertá-lo. Nada foi feito.",
                            "This Nomad has changed files: only the OFFICIAL version can fix it. Nothing was done."),
                          "vermelho")
            return None

        nova, atual = atualizacao.versao_tupla(conteudo.versao), atualizacao.versao_tupla(destino.versao)
        reinstalar = bool(destino.danificado) and aberto.oficial and nova is not None and atual is not None \
            and nova >= atual
        atualizar_codigo = atual is None or nova > atual or reinstalar
        if not atualizar_codigo:
            if nova == atual:
                self.escrever(T(f"O Nomad já está na versão mais recente ({destino.versao}).",
                                f"Nomad is already on the latest version ({destino.versao})."), "verde")
            else:
                self.escrever(T(f"O pacote tem a versão {conteudo.versao}, mais antiga que a instalada "
                                f"({destino.versao}). Por segurança, o Nomad não volta para versões antigas "
                                "(para voltar à versão anterior que você usava, use [4] Voltar).",
                                f"The package has version {conteudo.versao}, older than the installed one "
                                f"({destino.versao}). For safety, Nomad does not go back to older versions "
                                "(to return to the previous version you used, use [4] Go back)."), "amarelo")
            if not aberto.oficial:
                return None
        elif aberto.oficial:
            self.escrever(T("✓ Versão OFICIAL: assinatura do autor conferida.",
                            "✓ OFFICIAL version: author's signature verified."), "verde")
            if reinstalar and nova == atual:
                self.escrever(T("A mesma versão será reinstalada para consertar os arquivos alterados.",
                                "The same version will be reinstalled to fix the changed files."), "amarelo")
        else:
            self.aviso_nao_oficial()
            self.escrever(T(f"O arquivo contém o Nomad versão {conteudo.versao}, mas SEM a assinatura oficial.",
                            f"The file contains Nomad version {conteudo.versao}, but WITHOUT the official "
                            "signature."), "vermelho")
            confirmacao = self.perguntar(T("Para aceitar o risco, digite NAO OFICIAL: ",
                                           "To accept the risk, type NOT OFFICIAL: ")).strip().upper()
            if confirmacao not in ("NAO OFICIAL", "NÃO OFICIAL", "NOT OFFICIAL"):
                self.escrever(T("Atualização cancelada. Nada foi alterado.", "Update cancelled. Nothing was changed."))
                return None

        # Arquivos faltando: só com a lista ASSINADA da versão oficial (ou o manifesto do próprio destino).
        faltas: list = []
        if aberto.oficial:
            esperados = reparo.esperados_do_pacote(conteudo, aberto.extras, incluir_codigo=nova == atual)
            faltas = reparo.faltando(destino.raiz, [*esperados, *destino.faltando])
        elif destino.faltando:
            self.escrever(T("Arquivos faltando só são recuperados pela versão oficial.",
                            "Missing files are only recovered from the official version."), "amarelo")
        return self._aplicar(destino, aberto, origem, do_link_oficial, atualizar_codigo, faltas, itens_pasta)

    def _escolher_faltas(self, faltas: list) -> list:
        """Mostra o que falta e deixa o usuário escolher o que baixar."""
        total = sum(f.tamanho for f in faltas)
        self.escrever(T(f"ARQUIVOS FALTANDO ({len(faltas)}) · {reparo.tamanho_legivel(total)}",
                        f"MISSING FILES ({len(faltas)}) · {reparo.tamanho_legivel(total)}"), "amarelo")
        for f in faltas:
            self.escrever(f"  {f.caminho}  ({reparo.tamanho_legivel(f.tamanho)})")
        self.escrever(T("Cada arquivo é conferido com a assinatura oficial antes de ser colocado no Nomad.",
                        "Each file is checked against the official signature before going into Nomad."), "cinza")
        resposta = self.perguntar(T("Baixar? [S] Todos  [E] Escolher um por um  [N] Nenhum: ",
                                    "Download? [Y] All  [E] Choose one by one  [N] None: ")).strip().lower()
        if resposta in ("s", "sim", "y", "yes"):
            return list(faltas)
        if resposta in ("e", "escolher", "choose"):
            return [f for f in faltas
                    if sim(self.perguntar(f"  {f.caminho} ({reparo.tamanho_legivel(f.tamanho)})? [S/N] "))]
        return []

    def _liberar(self, raiz: Path, local: bool) -> tuple[bool, bool]:
        """HD protegido (modo portátil): libera para gravar. Devolve (ok, estava_protegido)."""
        protecao = self.protecao if local and self.protecao else protecao_hd.estado_protecao(raiz)
        if protecao not in ("ativa", "parcial"):
            return True, False
        try:
            if protecao_hd.remover_protecao(raiz, self.escrever):
                return True, True
        except protecao_hd.ErroProtecao as erro:
            self.escrever(T(f"Não foi possível liberar o HD: {erro}. Nada foi alterado.",
                            f"Could not unlock the drive: {erro}. Nothing was changed."), "vermelho")
            return False, True
        self.escrever(T("Não foi possível liberar o HD para gravação. Nada foi alterado.",
                        "Could not unlock the drive for writing. Nothing was changed."), "vermelho")
        return False, True

    def _proteger_de_novo(self, raiz: Path) -> None:
        try:
            protecao_hd.aplicar_protecao(raiz, self.escrever,
                                         permitir_disco_do_sistema=protecao_hd.esta_no_disco_do_sistema(raiz))
        except protecao_hd.ErroProtecao as erro:
            self.escrever(T(f"⚠ Reaplique a proteção com /proteger: {erro}",
                            f"⚠ Re-apply the protection with /proteger: {erro}"), "amarelo")

    def pasta_atualizacoes(self, raiz: Path) -> Path:
        return Path(raiz) / "pcs" / self.pc_id / "atualizacoes"

    def _reassinar(self, raiz: Path, candidatas) -> integridade.Manifesto:
        barra = terminal.BarraProgresso(T("Reassinando", "Re-signing"))
        novo = integridade.gerar_manifesto(raiz, barra)
        barra.fim()
        # Só fica a assinatura que confere com o código que está no disco agora; senão, versão não oficial.
        novo = integridade.com_assinatura(novo, chave_publica.CHAVE_PUBLICA_PACOTES, candidatas)
        integridade.salvar_manifesto(raiz, novo)
        return novo

    def _aplicar(self, destino: Destino, aberto, origem: str, do_link_oficial: bool, atualizar_codigo: bool,
                 faltas: list, itens_pasta) -> str | None:
        conteudo = aberto.conteudo
        plano = None
        if atualizar_codigo:
            plano = atualizacao.planejar(destino.raiz, conteudo, destino.versao)
            self.escrever(T("Atualização ", "Update ") + f"{plano.versao_atual} → {plano.versao_nova}"
                          + ("" if destino.local else f"  ({destino.raiz})"), "ciano")
            for pt, en, itens in (("alterados", "changed", plano.alterados), ("novos", "new", plano.adicionados),
                                  ("removidos", "removed", plano.removidos)):
                if itens:
                    self.escrever(T(f"  Arquivos {pt}", f"  Files {en}") + f" ({len(itens)}): " + ", ".join(itens[:8])
                                  + (T(f" e mais {len(itens) - 8}", f" and {len(itens) - 8} more")
                                     if len(itens) > 8 else ""))
            self.escrever(T("  Motor, modelos, logs, quarentena e configurações não serão tocados.",
                            "  Engine, models, logs, quarantine and settings will not be touched."), "cinza")
            if distribuicao.DESENVOLVEDOR and destino.local and atualizacao.eh_pacote_publico(conteudo):
                self.escrever(T("  ⚠ Este pacote é a versão PÚBLICA: esta cópia perde o nomad-D e os comandos de "
                                "manutenção. A sua versão de desenvolvedor se atualiza pelo construir.py.",
                                "  ⚠ This package is the PUBLIC version: this copy loses nomad-D and the "
                                "maintenance commands. Your developer version is updated with construir.py."),
                              "amarelo")
            confirmacao = self.perguntar(T("Para atualizar, digite ATUALIZAR: ", "To update, type UPDATE: ")).strip()
            if confirmacao not in ("ATUALIZAR", "UPDATE"):
                self.escrever(T("Atualização cancelada. Nada foi alterado.", "Update cancelled. Nothing was changed."))
                return None
        if faltas:
            faltas = self._escolher_faltas(faltas)
        elif not atualizar_codigo:
            self.escrever(T("Nenhum arquivo do Nomad está faltando.", "No Nomad file is missing."), "verde")
            return None
        if not atualizar_codigo and not faltas:
            self.escrever(T("Nada foi baixado.", "Nothing was downloaded."))
            return None

        raiz = destino.raiz
        liberado, estava_protegido = self._liberar(raiz, destino.local)
        if not liberado:
            return None
        pasta = self.pasta_atualizacoes(raiz)
        antigo = destino.manifesto.impressao_digital if destino.manifesto else "?"
        backup = novo = None
        resultado = reparo.Resultado()
        try:
            if atualizar_codigo:
                backup = atualizacao.aplicar(raiz, conteudo, pasta, destino.versao)
            if faltas:
                resultado = reparo.recuperar(raiz, faltas, conteudo, itens_pasta, self.escrever,
                                             barra=lambda nome: terminal.BarraProgresso(nome[:30]))
            no_manifesto = {c for c in (destino.manifesto.arquivos if destino.manifesto else {})}
            if atualizar_codigo or any(r.casefold() not in no_manifesto for r in resultado.recuperados):
                # Assinatura do autor: a do pacote oficial (código novo) ou a que já existia (só baixou extras).
                novo = self._reassinar(raiz, (aberto.assinatura_codigo if aberto.oficial else None,
                                              destino.manifesto.assinatura if destino.manifesto else None))
        except (atualizacao.ErroAtualizacao, integridade.ErroIntegridade) as erro:
            self.escrever(str(erro), "vermelho")
            return None
        finally:
            if estava_protegido:
                self._proteger_de_novo(raiz)
        if atualizar_codigo:
            atualizacao.registrar_historico(pasta, {
                "de": plano.versao_atual, "para": plano.versao_nova, "oficial": aberto.oficial,
                "origem": "link oficial" if do_link_oficial else origem, "local": str(raiz),
                "impressao_digital": novo.impressao_digital if novo else None,
                "recuperados": resultado.recuperados})
            rotulo = "" if aberto.oficial else T(" (NÃO OFICIAL)", " (UNOFFICIAL)")
            self.escrever(T(f"✓ Nomad atualizado para a versão {plano.versao_nova}{rotulo}.",
                            f"✓ Nomad updated to version {plano.versao_nova}{rotulo}.")
                          + ("" if destino.local else f"  ({raiz})"), "verde")
            self.escrever(T("  Backup da versão anterior: ", "  Backup of the previous version: ") + str(backup))
        return self._resumo(destino, resultado, antigo, novo, atualizar_codigo)

    def _resumo(self, destino: Destino, resultado, antigo: str, novo, trocou_codigo: bool) -> str | None:
        for rel in resultado.recuperados:
            self.escrever(T("  [✓] recuperado: ", "  [✓] recovered: ") + rel, "verde")
        for rel, motivo in resultado.falhas:
            self.escrever(T("  [✗] não recuperado: ", "  [✗] not recovered: ") + f"{rel} — {motivo}", "vermelho")
        if novo is not None:
            self.escrever(T("  Impressão digital antiga: ", "  Old fingerprint: ") + antigo)
            self.escrever(T("  Impressão digital NOVA:   ", "  NEW fingerprint:  ") + novo.impressao_digital
                          + T("  ← anote em outro lugar", "  ← write it down somewhere else"), "ciano")
        if destino.local and (trocou_codigo or novo is not None):
            self.escrever(T("O Nomad vai fechar agora. Abra de novo para usar a versão nova.",
                            "Nomad will close now. Open it again to use the new version."), "amarelo")
            return FECHAR
        if not destino.local:
            self.escrever(T("A cópia atualizada já pode ser usada.", "The updated copy is ready to use."), "cinza")
        return None

    # ------------------------------------------------------ [4] voltar --
    def backups(self, raiz: Path) -> list[Path]:
        """Backups guardados a cada atualização (do mais novo para o mais antigo)."""
        pasta = self.pasta_atualizacoes(raiz)
        if pasta.is_symlink() or not pasta.is_dir():
            return []
        achados = [p for p in pasta.glob("backup_*") if p.is_dir() and not p.is_symlink()]
        return sorted(achados, key=lambda p: p.stat().st_mtime, reverse=True)

    @staticmethod
    def conteudo_do_backup(backup: Path) -> tuple[atualizacao.Conteudo, str | None]:
        """O código guardado no backup (como um pacote) e a assinatura do manifesto daquela época."""
        arquivos: dict[str, bytes] = {}
        for p in sorted(backup.rglob("*")):
            rel = p.relative_to(backup).as_posix()
            if p.is_symlink() or not p.is_file() or rel.split("/", 1)[0] in MANTIDOS_DO_BACKUP:
                continue
            if rel in atualizacao.IGNORADOS:
                continue
            if rel not in atualizacao.ARQUIVOS_RAIZ and not rel.startswith(atualizacao.PASTA_CODIGO + "/"):
                raise atualizacao.ErroAtualizacao(T(f"o backup tem um arquivo fora do lugar: {rel}",
                                                    f"the backup has a misplaced file: {rel}"))
            arquivos[rel] = p.read_bytes()
        for obrigatorio in atualizacao.OBRIGATORIOS:
            if obrigatorio not in arquivos:
                raise atualizacao.ErroAtualizacao(T(f"o backup está incompleto (falta {obrigatorio})",
                                                    f"the backup is incomplete ({obrigatorio} is missing)"))
        versao = atualizacao.versao_instalada(backup)
        assinatura = None
        try:
            dados = json.loads((backup / atualizacao.IGNORADOS[0]).read_text(encoding="utf-8"))
            assinatura = integridade.manifesto_de_json(dados).assinatura
        except (OSError, ValueError, integridade.ErroIntegridade):
            pass
        return atualizacao.Conteudo(versao, arquivos), assinatura

    def voltar(self, destino: Destino) -> str | None:
        lista = self.backups(destino.raiz)
        if not lista:
            self.escrever(T("Não há versão anterior guardada neste PC (o backup é feito a cada atualização).",
                            "There is no previous version saved on this PC (a backup is made at each update)."),
                          "amarelo")
            return None
        backup = lista[0]
        try:
            conteudo, assinatura = self.conteudo_do_backup(backup)
        except (atualizacao.ErroAtualizacao, OSError) as erro:
            self.escrever(T(f"Não foi possível usar o backup: {erro}", f"Could not use the backup: {erro}"),
                          "vermelho")
            return None
        oficial = assinatura is not None and integridade.conferir_assinatura(
            chave_publica.CHAVE_PUBLICA_PACOTES, integridade.entradas_de_bytes(conteudo.arquivos), assinatura)
        rotulo = T("OFICIAL", "OFFICIAL") if oficial else T("NÃO OFICIAL", "UNOFFICIAL")
        self.escrever(T(f"Versão anterior guardada: {conteudo.versao} ({rotulo}), de {backup.name}.",
                        f"Saved previous version: {conteudo.versao} ({rotulo}), from {backup.name}."),
                      "verde" if oficial else "amarelo")
        self.escrever(T(f"Hoje está a versão {destino.versao}. Versões antigas podem ter falhas que já foram "
                        "corrigidas: volte só se a versão atual estiver com problema.",
                        f"Version {destino.versao} is installed now. Older versions may have flaws that were "
                        "already fixed: only go back if the current version has a problem."), "amarelo")
        if self.perguntar(T("Para voltar, digite VOLTAR: ", "To go back, type GO BACK: ")).strip() \
                not in ("VOLTAR", "GO BACK"):
            return self._cancelado()
        liberado, estava_protegido = self._liberar(destino.raiz, destino.local)
        if not liberado:
            return None
        antigo = destino.manifesto.impressao_digital if destino.manifesto else "?"
        try:
            atualizacao.aplicar(destino.raiz, conteudo, self.pasta_atualizacoes(destino.raiz), destino.versao)
            novo = self._reassinar(destino.raiz, (assinatura,))
        except (atualizacao.ErroAtualizacao, integridade.ErroIntegridade) as erro:
            self.escrever(str(erro), "vermelho")
            return None
        finally:
            if estava_protegido:
                self._proteger_de_novo(destino.raiz)
        atualizacao.registrar_historico(self.pasta_atualizacoes(destino.raiz), {
            "de": destino.versao, "para": conteudo.versao, "oficial": oficial, "origem": "voltar",
            "local": str(destino.raiz), "impressao_digital": novo.impressao_digital, "recuperados": []})
        self.escrever(T(f"✓ O Nomad voltou para a versão {conteudo.versao}.",
                        f"✓ Nomad went back to version {conteudo.versao}."), "verde")
        return self._resumo(destino, reparo.Resultado(), antigo, novo, True)

    # ----------------------------------------------------- [5] reparar --
    def reparar(self, destino: Destino) -> str | None:
        if destino.danificado:
            self.escrever(T("Há arquivos ALTERADOS (não só faltando): o reparo não aprova arquivos mexidos. "
                            "Use [1] Versão oficial para reinstalar o código.",
                            "There are CHANGED files (not only missing): repair does not approve tampered files. "
                            "Use [1] Official version to reinstall the code."), "amarelo")
            for rel in destino.danificado[:10]:
                self.escrever(f"  • {rel}", "amarelo")
            return None
        if not destino.faltando:
            self.escrever(T("Nenhum arquivo do Nomad está faltando.", "No Nomad file is missing."), "verde")
            return None
        extras = [f for f in destino.faltando if f.caminho.startswith(baixador.PASTAS_DESTINO)]
        codigo = [f for f in destino.faltando if f not in extras]
        resultado = reparo.Resultado()
        novo = None
        if extras:
            self.escrever(T(f"Faltam {len(extras)} arquivo(s) de motor ou modelo. Eles vêm da lista oficial de "
                            "downloads (GitHub e Hugging Face), conferidos pelo SHA-256.",
                            f"{len(extras)} engine or model file(s) missing. They come from the official download "
                            "list (GitHub and Hugging Face), checked by SHA-256."), "amarelo")
            for f in extras:
                self.escrever(f"  {f.caminho}  ({reparo.tamanho_legivel(f.tamanho)})")
            if sim(self.perguntar(T("Baixar pela internet? [S/N] ", "Download over the internet? [Y/N] "))):
                resultado = reparo.recuperar(destino.raiz, extras, None, None, self.escrever,
                                             barra=lambda nome: terminal.BarraProgresso(nome[:30]))
        if codigo:
            self.escrever(T(f"Faltam {len(codigo)} arquivo(s) do código: eles vêm do pacote oficial.",
                            f"{len(codigo)} code file(s) missing: they come from the official package."), "amarelo")
            r = self.oficial(Destino(destino.raiz, destino.versao, destino.local, destino.manifesto, tuple(codigo)))
            if r == FECHAR:
                return FECHAR
        elif resultado.recuperados:
            # Os arquivos voltaram exatamente como estavam no manifesto: ele continua valendo.
            novo = None
        return self._resumo(destino, resultado, "", novo, False)
