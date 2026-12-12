"""
Estado de uma sessão do Nomad e o conteúdo do /status.

A sessão é montada pelo inicio.py depois que a integridade foi verificada e o
dono do PC deu consentimento. Tudo que o /status mostra sai daqui, tanto no
chat quanto em "iniciar_nomad.bat /status".
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import chave_publica, compatibilidade, desempenho, distribuicao, integridade as _integridade, local, \
    preferencias, versoes
from . import NOME
from .edicoes import POR_CODIGO, Edicao
from .idioma import T
from .identificacao import InfoPC
from .integridade import Manifesto, ResultadoVerificacao
from .protecao_hd import Alerta, esta_no_disco_do_sistema

Linha = tuple[str, str | None]          # (texto, cor)


def eh_administrador() -> bool:
    if os.name != "nt":
        return False
    try:
        import ctypes
        return bool(ctypes.WinDLL("shell32").IsUserAnAdmin())
    except (OSError, AttributeError):
        return False


@dataclass
class Sessao:
    raiz: Path
    manifesto: Manifesto
    integridade: ResultadoVerificacao
    pc: InfoPC
    protecao: str
    alertas_raiz: list[Alerta]
    compat: compatibilidade.Compatibilidade
    config: versoes.ConfigModelos
    escolha: versoes.Escolha
    desempenho: dict
    admin: bool
    modo: str = "leigo"
    porteiro: object | None = None          # Porteiro (None fora do Windows)
    motor: object | None = None             # Motor do KoboldCpp (ligado pelo chat)
    pastas: dict[str, str] = field(default_factory=dict)
    avisos_extra: list[str] = field(default_factory=list)
    edicao_codigo: str = "p"
    versao_ia_dev: str | None = None        # no nomad-D: versão da IA escolhida com /versao (None = automática)
    faltando_extras: tuple[str, ...] = ()   # motor/modelos que ainda não foram baixados (não bloqueiam)

    # ------------------------------------------------------------------
    @property
    def edicao(self) -> Edicao:
        return POR_CODIGO[self.edicao_codigo]

    def definir_edicao(self, codigo: str) -> None:
        """Troca a edição (P, L ou D) e recalcula a versão da IA."""
        self.edicao_codigo = codigo
        if codigo != "d":
            self.versao_ia_dev = None
        self.reescolher_versao()

    def reescolher_versao(self) -> None:
        """Recalcula a versão da IA com o que está no HD agora."""
        forcada = self.versao_ia_dev if self.edicao.desenvolvedor else self.edicao.versao_ia
        self.escolha = versoes.escolher(self.raiz, self.compat.hardware, self.config, forcada)

    @property
    def emergencia(self) -> bool:
        return self.escolha.versao == "emergencia"

    @property
    def edicao_exibida(self) -> Edicao:
        """Sem IA, o nomad-P e o nomad-L aparecem como nomad-0 (o nomad-D continua nomad-D)."""
        if self.emergencia and not self.edicao.desenvolvedor:
            return POR_CODIGO["0"]
        return self.edicao

    def definir_modo(self, modo: str) -> None:
        preferencias.gravar(self.pc.pasta, "modo", modo)
        self.modo = modo

    @property
    def na_raiz_do_sistema(self) -> bool:
        return esta_no_disco_do_sistema(self.raiz)

    @property
    def instalado(self) -> bool:
        return local.instalado(self.raiz)

    @property
    def assinatura(self) -> str:
        """'oficial', 'ausente' (versão não oficial) ou 'invalida' (o inicio.py não deixa abrir assim)."""
        return _integridade.estado_assinatura(self.manifesto, chave_publica.CHAVE_PUBLICA_PACOTES)

    # ------------------------------------------------------------------
    def avisos_de_abertura(self) -> list[Linha]:
        """Avisos curtos que aparecem logo abaixo do banner."""
        avisos: list[Linha] = []
        for a in self.alertas_raiz:
            avisos.append((T("⚠ Raiz do HD: ", "⚠ Drive root: ") + f"{a.caminho} — {a.motivo}",
                           "vermelho" if a.gravidade == "alta" else "amarelo"))
        if self.assinatura != "oficial":
            avisos.append((T("⚠ Versão NÃO OFICIAL do Nomad (sem a assinatura do autor). Use /status para detalhes.",
                             "⚠ UNOFFICIAL Nomad version (no author signature). Use /status for details."),
                           "vermelho"))
        if self.faltando_extras:
            avisos.append((T(f"⚠ Faltam {len(self.faltando_extras)} arquivo(s) de motor ou modelo: use /baixar "
                             "para baixar.", f"⚠ {len(self.faltando_extras)} engine or model file(s) missing: use "
                             "/baixar to download."), "amarelo"))
        if (not self.instalado and self.protecao in ("inativa", "parcial") and not self.na_raiz_do_sistema
                and self.edicao.desenvolvedor):
            avisos.append((T(f"⚠ Proteção do HD {self.protecao}: use /proteger",
                             f"⚠ Drive protection {self.protecao}: use /proteger"), "amarelo"))
        for a in (*self.escolha.avisos, *self.compat.alertas, *self.avisos_extra):
            avisos.append((f"⚠ {a}", "amarelo"))
        if self.escolha.versao == "emergencia":
            avisos.append((T("Modo de Emergência: sem IA neste PC. Use /status para ver o motivo.",
                             "Emergency Mode: no AI on this PC. Use /status to see why."), "vermelho"))
        return avisos

    def linhas_status(self) -> list[Linha]:
        r, e, pc = self.integridade, self.escolha, self.pc
        linhas: list[Linha] = [(T("INTEGRIDADE", "INTEGRITY"), "ciano")]
        linhas.append((f"  ✓ OK · {r.arquivos_verificados} " + T("arquivos", "files") + f" · {r.duracao:.1f} s", "verde"))
        if r.por_amostragem:
            linhas.append((T(f"  {len(r.por_amostragem)} arquivo(s) grande(s) conferido(s) por amostragem "
                             "(use /status completo para conferir byte a byte)",
                             f"  {len(r.por_amostragem)} large file(s) checked by sampling "
                             "(use /status completo to check byte by byte)"), None))
        linhas.append((T("  Impressão digital: ", "  Fingerprint: ") + self.manifesto.impressao_digital
                       + T("  (compare com a que você anotou)", "  (compare with the one you wrote down)"),
                       None))
        assinatura = self.assinatura
        linhas.append((T("  Versão: ", "  Version: ") + f"{NOME} {self.manifesto.versao_nomad} · "
                       + {"oficial": T("OFICIAL (assinatura do autor conferida)", "OFFICIAL (author signature verified)"),
                          "ausente": T("NÃO OFICIAL (sem a assinatura do autor)", "UNOFFICIAL (no author signature)"),
                          "invalida": T("ASSINATURA INVÁLIDA", "INVALID SIGNATURE")}[assinatura],
                       "verde" if assinatura == "oficial" else "vermelho"))
        pt, en = local.descricao(self.raiz)
        linhas.append((T("  Execução: ", "  Running: ") + T(pt, en) + " · "
                       + (T("distribuição de desenvolvedor", "developer distribution") if distribuicao.DESENVOLVEDOR
                          else T("distribuição pública", "public distribution")), None))
        if not self.instalado:
            linhas.append((T("  Proteção do HD: ", "  Drive protection: ") + self.protecao
                           + (T(" (Nomad no disco do Windows: modo de teste)", " (Nomad on the Windows disk: test mode)")
                              if self.na_raiz_do_sistema else ""), None))
        for rel in self.faltando_extras:
            linhas.append((T("  Falta baixar: ", "  Not downloaded yet: ") + rel, "amarelo"))

        linhas.append(("", None))
        linhas.append((T("ESTE PC", "THIS PC"), "ciano"))
        linhas.append((f"  {pc.nome} · ID {pc.id}" + ("" if pc.origem == "machine_guid" else T(" (ID alternativo)",
                                                                                              " (fallback ID)")), None))
        hw = self.compat.hardware

        def gb(v):
            return "?" if v is None else (f"{v:.0f}" if abs(v - round(v)) < 0.05 else f"{v:.1f}".replace(".", ","))

        ram = f"RAM {gb(hw.ram_total_gb)} GB" + (T(f" (livre: {gb(hw.ram_livre_gb)} GB)", f" (free: {gb(hw.ram_livre_gb)} GB)")
                                                 if hw.ram_livre_gb is not None else "")
        placa = f"{hw.gpu_nome} {gb(hw.vram_gb)} GB" if hw.gpu_nome else T("sem placa de vídeo dedicada",
                                                                            "no dedicated graphics card")
        avx2 = {True: T("sim", "yes"), False: T("não", "no"), None: T("não detectado", "not detected")}[hw.avx2]
        linhas.append((f"  {ram} · {placa} · AVX2: {avx2}", None))
        for n in self.compat.nao_detectado:
            linhas.append((T("  ? Não detectado: ", "  ? Not detected: ") + n, "amarelo"))

        def mbs(v):
            return f"{v:,.0f} MB/s".replace(",", ".") if isinstance(v, (int, float)) else T("não medido", "not measured")

        d = self.desempenho
        linhas.append((T("  Leitura: HD do Nomad ", "  Read speed: Nomad drive ") + mbs(d.get('leitura_hd_nomad_mb_s'))
                       + T(" · disco do Windows ", " · Windows disk ") + mbs(d.get('leitura_disco_sistema_mb_s')), None))
        linhas.append((T("  Rodando como administrador: ", "  Running as administrator: ")
                       + (T("sim", "yes") if self.admin else T("não", "no")), None))

        linhas.append(("", None))
        ed = self.edicao_exibida
        linhas.append((T("EDIÇÃO E IA", "EDITION AND AI"), "ciano"))
        linhas.append((f"  {ed.nome} · {ed.descricao()}", ed.cor))
        nomes_ia = {"normal": T("Normal", "Normal"), "lite": T("Lite", "Lite"),
                    "emergencia": T("EMERGÊNCIA (sem IA)", "EMERGENCY (no AI)")}
        cor = {"normal": "verde", "lite": "amarelo", "emergencia": "vermelho"}[e.versao]
        linhas.append((T("  IA: ", "  AI: ") + nomes_ia[e.versao] + " — " + " · ".join(e.motivos), cor))
        if e.modelo_geral:
            # O nome do modelo só aparece no /modelo; aqui fica só a versão da IA (Normal ou Lite).
            linhas.append((T("  Motor: ", "  Engine: ") + str(e.motor), None))
            from . import baixador
            for rel in baixador.diferentes_da_lista(self.raiz, self.manifesto):
                linhas.append((T(f"  ⚠ {rel} não é o arquivo da lista oficial (versão diferente ou trocado à mão)",
                                 f"  ⚠ {rel} is not the file in the official list (different version or replaced "
                                 "by hand)"), "amarelo"))
            m = self.motor
            if m is not None:
                situacao = {"carregando": T("carregando...", "loading..."), "pronto": T("pronta", "ready"),
                            "falhou": T("falhou", "failed"), "parado": T("desligada", "off")
                            }.get(m.estado.situacao, m.estado.situacao)
                extra = f" · {m.estado.tokens_por_segundo:.1f} tokens/s" if m.estado.tokens_por_segundo else ""
                cor_ia = {"pronto": "verde", "falhou": "vermelho"}.get(m.estado.situacao)
                linhas.append((T("  Estado da IA: ", "  AI status: ") + situacao + extra
                               + (f" ({m.estado.detalhe})" if m.estado.situacao == "falhou" else ""), cor_ia))
        for a in e.avisos:
            linhas.append((f"  ⚠ {a}", "amarelo"))
        linhas.append((T("  Modo de explicação: ", "  Explanation mode: ")
                       + (T("leigo", "simple") if self.modo == "leigo" else T("técnico", "technical")), None))
        return linhas


class _ProcessosIndisponiveis:
    """Sem psutil, o porteiro trata todo processo como inexistente (nenhum pode ser encerrado)."""

    def info(self, pid: int):
        return None

    def pids_do_nomad(self) -> frozenset[int]:
        return frozenset({os.getpid()})


def criar_porteiro(raiz: Path) -> tuple[object | None, str | None]:
    """(porteiro, aviso). Lança ErroRegras se o regras.json for inválido (o Nomad não inicia)."""
    from .porteiro import Porteiro
    from .regras import carregar_regras
    regras = carregar_regras(Path(raiz) / "nomad" / "regras.json")
    if os.name != "nt":
        return None, "ferramentas indisponíveis: o Nomad só age em PCs com Windows"
    from .sistema_windows import ProcessosWindows, SistemaWindows
    try:
        sistema = SistemaWindows(raiz)
    except (RuntimeError, OSError) as e:
        return None, f"ferramentas desligadas: o porteiro não conseguiu ler o sistema ({e})"
    try:
        processos = ProcessosWindows()
    except RuntimeError:
        processos = _ProcessosIndisponiveis()
    return Porteiro(sistema, processos, regras), None


def montar(raiz: Path, manifesto: Manifesto, integridade: ResultadoVerificacao, pc: InfoPC, protecao: str,
           alertas_raiz: list[Alerta], mostrar: Callable[[str], None]) -> Sessao:
    """Lê/gera compatibilidade e desempenho e escolhe a versão.
    Pode lançar versoes.ErroConfig ou regras.ErroRegras (o Nomad não inicia)."""
    from .prompts import pastas_do_usuario
    porteiro, aviso_porteiro = criar_porteiro(raiz)
    config = versoes.carregar_config(raiz)
    compat = compatibilidade.obter(raiz, pc.pasta, pc.id, mostrar)
    escolha = versoes.escolher(raiz, compat.hardware, config, "normal")   # nomad-P até o menu escolher
    medida = desempenho.garantir(raiz, pc.pasta, mostrar)
    modo = preferencias.ler(pc.pasta, "modo") or "leigo"
    sessao = Sessao(raiz, manifesto, integridade, pc, protecao, alertas_raiz, compat, config, escolha, medida,
                    eh_administrador(), modo, porteiro=porteiro, pastas=pastas_do_usuario())
    if aviso_porteiro:
        sessao.avisos_extra.append(aviso_porteiro)
    return sessao
