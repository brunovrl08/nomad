"""
PORTEIRO — núcleo de segurança do Nomad.

Toda ação proposta pelo LLM passa por aqui ANTES de qualquer coisa acontecer.
O porteiro decide em CÓDIGO (nunca pelo prompt) se a ação é:

    🟢 LIVRE        executa direto
    🟡 CONFIRMAÇÃO  mostra o quê/onde/por quê e espera o "sim" do usuário
    🔴 BLOQUEADO    nunca executa

Pipeline de uma proposta:
    1. Validação do JSON (esquema estrito; qualquer coisa estranha → rejeição)
    2. Registro (a ação existe no catálogo? é proibida?)
    3. Normalização de cada alvo (caminho, processo, chave de registro)
    4. Classificação de cada alvo (efeito × zona)
    5. Agregação (vale o nível MAIS ALTO) + ação em massa + regras.json (só sobe)
    6. Decisão (com tudo que o log e a tela de confirmação precisam)
    7. revalidar(): chamada imediatamente antes de executar; se o alvo mudou
       desde a aprovação (arquivo trocado por link, PID reutilizado, pasta com
       mais itens...), a execução é abortada e pede-se nova confirmação.

Na dúvida, o porteiro SOBE o nível. Qualquer erro inesperado vira BLOQUEADO.
"""
from __future__ import annotations

import ipaddress
import json
import re
from dataclasses import dataclass, field
from typing import Any, Mapping

from .catalogo import (
    ACOES_PROIBIDAS, CATALOGO, NIVEL_MINIMO_POR_EFEITO, AcaoSpec, ArgSpec, Efeito, Nivel, TipoArg,
)
from .normalizacao import (
    CaminhoInvalido, CaminhoProibido, CaminhoTextual, normalizar_caminho,
    normalizar_chave_registro, texto_seguro,
)
from .regras import ErroRegras, Regras
from .sistema import VOLUME_REDE, Localizacao, Resolucao, SistemaArquivos, SistemaProcessos
from .zonas import MOTIVO_RAIZ_DO_SISTEMA, Zona, classificar_localizacao, nivel_da_matriz

TAMANHO_MAXIMO_PROPOSTA = 2_000_000     # comporta conteúdo de arquivo de até 1 MB
PROFUNDIDADE_MAXIMA = 5
NOS_MAXIMOS = 20_000
LIMITE_CONTAGEM = 200_000               # itens contados dentro de uma pasta antes de desistir
CAMPOS_PROPOSTA = frozenset({"ferramenta", "acao", "argumentos", "motivo"})

_NOME_SIMPLES = re.compile(r"^[a-z_]{1,40}$")
_HASH = re.compile(r"^(?:[0-9a-fA-F]{32}|[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$")
_HOST = re.compile(
    r"^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)*"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")

PIDS_DO_NUCLEO = frozenset({0, 4})
PROCESSOS_CRITICOS = frozenset({
    "system", "system idle process", "registry", "memory compression", "secure system",
    "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe",
    "lsass.exe", "lsaiso.exe",
})
PROCESSOS_DEFENDER = frozenset({
    "msmpeng.exe", "nissrv.exe", "mpdefendercoreservice.exe",
    "securityhealthservice.exe", "mssense.exe",
})

DESCRICAO_EFEITO = {
    Efeito.LER: "só lê",
    Efeito.CRIAR: "cria algo novo",
    Efeito.MODIFICAR: "altera, move ou renomeia",
    Efeito.REMOVER: "manda para a Lixeira ou para a quarentena",
    Efeito.ALTERAR_SISTEMA: "altera configurações do Windows",
    Efeito.ENCERRAR_PROCESSO: "encerra um processo",
    Efeito.REDE: "usa a internet/rede",
    Efeito.INSTALAR: "instala ou desinstala programas",
    Efeito.INTERNO: "grava dados do próprio Nomad",
}


class PropostaInvalida(ValueError):
    """A proposta do LLM está malformada. Ele deve corrigir e propor de novo."""


# ---------------------------------------------------------------------------
# Resultado
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AlvoAvaliado:
    argumento: str
    tipo: str                       # "caminho" | "processo" | "registro"
    exibicao: str                   # já seguro para a tela
    papel: Efeito                   # o que acontece com este alvo (após ajustes)
    nivel: Nivel
    zonas: tuple[str, ...] = ()
    motivos: tuple[str, ...] = ()   # por que este alvo tem este nível
    avisos: tuple[str, ...] = ()
    itens: int = 1
    contagem_completa: bool = True
    requer_admin: bool = False
    impressao: tuple = ()


@dataclass(frozen=True)
class Decisao:
    nivel: Nivel
    categoria: str                  # ok | formato | desconhecida | proibida | alvo | erro
    acao: str | None
    resumo: str                     # O QUÊ / ONDE, gerado pelo código
    motivos: tuple[str, ...]
    avisos: tuple[str, ...] = ()
    alvos: tuple[AlvoAvaliado, ...] = ()
    em_massa: bool = False
    qtd_itens: int = 0
    contagem_completa: bool = True
    requer_admin: bool = False
    reversivel: bool = True
    motivo_ia: str | None = None    # POR QUÊ, escrito pelo LLM (mostrado como "explicação da IA")
    proposta_json: str | None = field(default=None, repr=False)
    argumentos: Mapping[str, Any] = field(default_factory=dict, repr=False)   # já normalizados (para executar)

    @property
    def valida(self) -> bool:
        """False quando o LLM mandou algo malformado e precisa refazer."""
        return self.categoria != "formato"

    @property
    def pode_executar(self) -> bool:
        return self.nivel != Nivel.BLOQUEADO

    @property
    def mensagem_para_ia(self) -> str:
        if self.categoria == "formato":
            return ("PROPOSTA REJEITADA: " + "; ".join(self.motivos) + ". Corrija e envie de novo no formato "
                    '{"ferramenta": "...", "acao": "...", "argumentos": {...}, "motivo": "..."}.')
        if self.nivel == Nivel.BLOQUEADO:
            return ("AÇÃO BLOQUEADA PELO PORTEIRO: " + "; ".join(self.motivos) + ". Esta decisão é final: "
                    "não tente o mesmo efeito por outro caminho, outra ferramenta ou outro formato. "
                    "Explique ao usuário, com suas palavras, o que foi bloqueado e por quê.")
        if self.nivel == Nivel.CONFIRMACAO:
            return "Ação aguardando a confirmação do usuário."
        return ""

    def impressao(self) -> tuple:
        # Ordenada: a mesma proposta pode chegar com os argumentos em outra ordem na revalidação.
        return tuple(sorted((a.impressao for a in self.alvos), key=repr))

    def para_log(self) -> dict:
        return {
            "acao": self.acao,
            "nivel": self.nivel.name,
            "categoria": self.categoria,
            "resumo": self.resumo,
            "motivos": list(self.motivos),
            "avisos": list(self.avisos),
            "alvos": [
                {"argumento": a.argumento, "tipo": a.tipo, "alvo": a.exibicao, "papel": a.papel.value,
                 "nivel": a.nivel.name, "zonas": list(a.zonas), "itens": a.itens}
                for a in self.alvos
            ],
            "em_massa": self.em_massa,
            "qtd_itens": self.qtd_itens,
            "contagem_completa": self.contagem_completa,
            "requer_admin": self.requer_admin,
            "reversivel": self.reversivel,
            "motivo_ia": self.motivo_ia,
        }

    @staticmethod
    def bloqueada(categoria: str, acao: str | None, motivo: str, proposta_json: str | None = None) -> "Decisao":
        return Decisao(nivel=Nivel.BLOQUEADO, categoria=categoria, acao=acao,
                       resumo=texto_seguro(acao or "proposta inválida"), motivos=(motivo,),
                       proposta_json=proposta_json)


class _Valores(dict):
    """Para preencher os modelos de resumo sem quebrar se faltar um argumento opcional."""

    def __missing__(self, chave: str) -> str:
        return ""


# Destino de cada ação que cria ou move coisas (o que o modelo poderia usar para "fazer uma quarentena").
_DESTINOS = {"arquivos.mover": "destino", "arquivos.criar_pasta": "caminho", "arquivos.criar_arquivo": "caminho",
             "arquivos.renomear": "novo_nome"}


def _quarentena_improvisada(acao: str, valores: dict, alvos: list) -> list[tuple[Nivel, str]]:
    """Bloqueia mover/criar/renomear para uma pasta "quarentena" que não é a do Nomad.

    Mover para uma pasta qualquer não isola nada (os arquivos continuam abrindo e ficam fora do
    índice); o caminho certo é quarentena.isolar, que aceita arquivos e pastas.
    """
    chave = _DESTINOS.get(acao)
    destino = valores.get(chave) if chave else None
    if not isinstance(destino, CaminhoTextual):
        return []
    if not any(c.casefold().startswith(("quarentena", "quarantine")) for c in destino.componentes):
        return []
    if any(a.argumento == chave and Zona.NOMAD.value in a.zonas for a in alvos):
        return []                                       # a do Nomad já é protegida pelas zonas
    return [(Nivel.BLOQUEADO, "isso não coloca nada em quarentena (os arquivos continuariam abrindo); "
                              "para isolar, use quarentena.isolar, que aceita arquivos e pastas")]


def _unicos(itens) -> tuple:
    vistos, saida = set(), []
    for i in itens:
        if i not in vistos:
            vistos.add(i)
            saida.append(i)
    return tuple(saida)


# ---------------------------------------------------------------------------
# Porteiro
# ---------------------------------------------------------------------------
class Porteiro:
    def __init__(self, sistema: SistemaArquivos, processos: SistemaProcessos, regras: Regras) -> None:
        self._sistema = sistema
        self._processos = processos
        self._regras = regras
        self._pastas = sistema.pastas()
        self._variaveis = {k.upper(): v for k, v in sistema.variaveis().items()}
        self._extras = self._resolver_zonas_extras()

    @property
    def regras(self) -> Regras:
        return self._regras

    def _resolver_zonas_extras(self) -> tuple[tuple[Localizacao, Zona], ...]:
        extras: list[tuple[Localizacao, Zona]] = []
        for caminho, zona in self._regras.zonas_extras:
            try:
                ct = normalizar_caminho(caminho, self._variaveis)
            except (CaminhoInvalido, CaminhoProibido) as e:
                raise ErroRegras(f"zonas_extras: caminho inválido '{caminho}': {e}") from None
            if ct.unc:
                raise ErroRegras("zonas_extras não aceita caminhos de rede")
            res = self._sistema.resolver(ct)
            for loc in (res.objeto, *res.destinos):
                extras.append((loc, zona))
        return tuple(extras)

    # ----------------------------------------------------------- entrada --
    def avaliar(self, proposta: str | bytes | Mapping[str, Any]) -> Decisao:
        """Avalia UMA proposta do LLM. Nunca lança exceção: erro vira BLOQUEADO."""
        try:
            dados = self._interpretar(proposta)
            ferramenta, acao, argumentos, motivo = self._validar_topo(dados)
        except PropostaInvalida as e:
            return Decisao.bloqueada("formato", None, str(e))
        except Exception as e:  # noqa: BLE001 — qualquer surpresa bloqueia
            return Decisao.bloqueada("erro", None, f"erro interno ao ler a proposta ({type(e).__name__})")

        nome = f"{ferramenta}.{acao}"
        proposta_json = json.dumps(dados, ensure_ascii=False, sort_keys=True)
        if nome in ACOES_PROIBIDAS:
            return Decisao.bloqueada("proibida", nome,
                                     "ação proibida: o Nomad nunca faz isso, nem com confirmação", proposta_json)
        spec = CATALOGO.get(nome)
        if spec is None:
            return Decisao.bloqueada("desconhecida", nome,
                                     "ação fora da lista de ferramentas registradas", proposta_json)
        try:
            return self._avaliar_acao(spec, argumentos, motivo, proposta_json)
        except PropostaInvalida as e:
            return Decisao.bloqueada("formato", nome, str(e), proposta_json)
        except CaminhoInvalido as e:
            return Decisao.bloqueada("formato", nome, f"caminho inválido: {e}", proposta_json)
        except CaminhoProibido as e:
            return Decisao.bloqueada("alvo", nome, f"alvo proibido: {e}", proposta_json)
        except Exception as e:  # noqa: BLE001
            return Decisao.bloqueada("erro", nome,
                                     f"erro interno ao avaliar ({type(e).__name__}); bloqueado por segurança",
                                     proposta_json)

    def revalidar(self, decisao: Decisao) -> tuple[bool, Decisao]:
        """Chamar IMEDIATAMENTE antes de executar uma ação aprovada.

        Devolve (True, nova) se tudo continua igual ao que o usuário aprovou.
        Devolve (False, nova) se algo mudou: a execução deve parar e pedir
        nova confirmação mostrando a nova decisão.
        """
        if decisao.proposta_json is None or decisao.nivel == Nivel.BLOQUEADO:
            return False, decisao
        nova = self.avaliar(decisao.proposta_json)
        mesma = (nova.nivel == decisao.nivel
                 and nova.impressao() == decisao.impressao()
                 and nova.qtd_itens == decisao.qtd_itens)
        return mesma, nova

    # ------------------------------------------------- validação do JSON --
    @staticmethod
    def _sem_duplicadas(pares: list[tuple[str, Any]]) -> dict:
        d: dict = {}
        for k, v in pares:
            if k in d:
                raise PropostaInvalida(f"campo repetido no JSON: '{texto_seguro(k, 40)}'")
            d[k] = v
        return d

    @staticmethod
    def _sem_constantes(nome: str) -> Any:
        raise PropostaInvalida(f"valor não permitido no JSON: {nome}")

    def _interpretar(self, proposta: str | bytes | Mapping[str, Any]) -> dict:
        if isinstance(proposta, bytes):
            try:
                proposta = proposta.decode("utf-8")
            except UnicodeDecodeError:
                raise PropostaInvalida("a proposta não está em UTF-8") from None
        if isinstance(proposta, Mapping):
            # Vem já como objeto (do cérebro). Passa por ida e volta em JSON para
            # garantir que só há tipos JSON puros.
            try:
                proposta = json.dumps(proposta, ensure_ascii=False, allow_nan=False)
            except (TypeError, ValueError, RecursionError):
                raise PropostaInvalida("a proposta contém valores que não são JSON") from None
        if not isinstance(proposta, str):
            raise PropostaInvalida("a proposta precisa ser um objeto JSON")
        if len(proposta) > TAMANHO_MAXIMO_PROPOSTA:
            raise PropostaInvalida("a proposta é grande demais")
        try:
            dados = json.loads(proposta, object_pairs_hook=self._sem_duplicadas,
                               parse_constant=self._sem_constantes)
        except PropostaInvalida:
            raise
        except (ValueError, RecursionError):
            raise PropostaInvalida("JSON malformado") from None
        self._checar_estrutura(dados)
        if not isinstance(dados, dict):
            raise PropostaInvalida("a proposta precisa ser um objeto JSON")
        return dados

    @staticmethod
    def _checar_estrutura(dados: Any) -> None:
        contador = 0
        pilha = [(dados, 0)]
        while pilha:
            item, prof = pilha.pop()
            contador += 1
            if contador > NOS_MAXIMOS:
                raise PropostaInvalida("a proposta tem itens demais")
            if prof > PROFUNDIDADE_MAXIMA:
                raise PropostaInvalida("a proposta tem aninhamento demais")
            if isinstance(item, dict):
                pilha.extend((v, prof + 1) for v in item.values())
            elif isinstance(item, list):
                pilha.extend((v, prof + 1) for v in item)

    @staticmethod
    def _validar_topo(dados: dict) -> tuple[str, str, dict, str | None]:
        extras = set(dados) - CAMPOS_PROPOSTA
        if extras:
            nomes = ", ".join(sorted(texto_seguro(e, 40) for e in extras))
            raise PropostaInvalida(f"campos não permitidos: {nomes}")
        ferramenta, acao = dados.get("ferramenta"), dados.get("acao")
        # Tolerância a um erro comum do modelo: "processos.listar" inteiro num campo só.
        # Só reorganiza o nome; a ação continua precisando existir no catálogo.
        if isinstance(ferramenta, str) and ferramenta.count(".") == 1:
            f, a = ferramenta.split(".")
            if acao in (None, "", a, ferramenta):
                ferramenta, acao = f, a
        if isinstance(ferramenta, str) and isinstance(acao, str) and acao.startswith(ferramenta + "."):
            acao = acao[len(ferramenta) + 1:]
        if not isinstance(ferramenta, str) or not _NOME_SIMPLES.match(ferramenta):
            raise PropostaInvalida("'ferramenta' ausente ou inválida")
        if not isinstance(acao, str) or not _NOME_SIMPLES.match(acao):
            raise PropostaInvalida("'acao' ausente ou inválida")
        argumentos = dados.get("argumentos", {})
        if not isinstance(argumentos, dict):
            raise PropostaInvalida("'argumentos' precisa ser um objeto")
        motivo = dados.get("motivo")
        if motivo is not None and (not isinstance(motivo, str) or len(motivo) > 1000):
            raise PropostaInvalida("'motivo' precisa ser um texto de até 1000 caracteres")
        return ferramenta, acao, argumentos, motivo

    # ----------------------------------------------------- avaliação ------
    def _avaliar_acao(self, spec: AcaoSpec, brutos: dict, motivo: str | None, proposta_json: str) -> Decisao:
        desconhecidos = set(brutos) - set(spec.argumentos)
        if desconhecidos:
            nomes = ", ".join(sorted(texto_seguro(d, 40) for d in desconhecidos))
            raise PropostaInvalida(f"argumentos não aceitos por {spec.nome}: {nomes}")
        for nome, arg in spec.argumentos.items():
            if arg.obrigatorio and nome not in brutos:
                raise PropostaInvalida(f"argumento obrigatório ausente: {nome}")

        valores: dict[str, Any] = {}
        alvos: list[AlvoAvaliado] = []
        # NOME depende do CAMINHO a que se refere, então vem por último.
        for nome in sorted(brutos, key=lambda n: spec.argumentos[n].tipo == TipoArg.NOME):
            arg, bruto = spec.argumentos[nome], brutos[nome]
            valores[nome], novos = self._validar_argumento(nome, arg, bruto, valores)
            alvos.extend(novos)

        nivel_acao = max(spec.nivel_minimo, NIVEL_MINIMO_POR_EFEITO[spec.efeito],
                         self._regras.nivel_minimo(spec.nome))
        # (nível, motivo): no fim, só ficam os motivos do nível final, para
        # que uma ação bloqueada mostre apenas o que a bloqueou.
        pares: list[tuple[Nivel, str]] = []
        if nivel_acao >= Nivel.CONFIRMACAO:
            piso_codigo = max(spec.nivel_minimo, NIVEL_MINIMO_POR_EFEITO[spec.efeito])
            if nivel_acao > piso_codigo:
                pares.append((nivel_acao, "nível definido no regras.json"))
            else:
                pares.append((nivel_acao, f"esta ação {DESCRICAO_EFEITO[spec.efeito]}"))
        for alvo in alvos:
            pares.extend((alvo.nivel, f"{alvo.exibicao}: {m}") for m in alvo.motivos)
        pares.extend(_quarentena_improvisada(spec.nome, valores, alvos))

        qtd = sum(a.itens for a in alvos if a.papel != Efeito.LER)
        completa = all(a.contagem_completa for a in alvos)
        limiar = self._regras.limiar_acao_em_massa
        em_massa = qtd > limiar
        if em_massa:
            mais = "" if completa else " ou mais"
            pares.append((Nivel.CONFIRMACAO, f"ação em massa: {qtd}{mais} itens (limite {limiar}); "
                                             "será preciso digitar o número de itens"))

        nivel = max([nivel_acao] + [n for n, _ in pares])
        motivos = [m for n, m in pares if n == nivel and n >= Nivel.CONFIRMACAO]
        avisos = _unicos(av for a in alvos for av in a.avisos)
        return Decisao(
            nivel=nivel,
            categoria="alvo" if nivel == Nivel.BLOQUEADO else "ok",
            acao=spec.nome,
            resumo=self._resumo(spec, valores),
            motivos=_unicos(motivos),
            avisos=avisos,
            alvos=tuple(alvos),
            em_massa=em_massa,
            qtd_itens=qtd,
            contagem_completa=completa,
            requer_admin=spec.requer_admin or any(a.requer_admin for a in alvos),
            reversivel=spec.reversivel,
            motivo_ia=texto_seguro(motivo, 500) if motivo else None,
            proposta_json=proposta_json,
            argumentos=self._argumentos_normalizados(valores),
        )

    @staticmethod
    def _argumentos_normalizados(valores: dict[str, Any]) -> dict[str, Any]:
        """Os argumentos como as ferramentas devem usá-los: caminhos já normalizados."""
        def um(v: Any) -> Any:
            if isinstance(v, CaminhoTextual):
                return v.exibicao + (f":{v.fluxo}" if v.fluxo else "")
            if isinstance(v, list):
                return [um(x) for x in v]
            return v
        return {k: um(v) for k, v in valores.items()}

    def _validar_argumento(self, nome: str, arg: ArgSpec, v: Any,
                           valores: dict[str, Any]) -> tuple[Any, list[AlvoAvaliado]]:
        t = arg.tipo
        if t == TipoArg.CAMINHO:
            ct = normalizar_caminho(v, self._variaveis)
            return ct, [self._avaliar_caminho(nome, ct, arg.papel)]

        if t == TipoArg.LISTA_CAMINHOS:
            if not isinstance(v, list) or not v:
                raise PropostaInvalida(f"'{nome}' precisa ser uma lista com pelo menos um caminho")
            if len(v) > arg.max_itens:
                raise PropostaInvalida(f"'{nome}' tem caminhos demais (máximo {arg.max_itens})")
            cts, vistos = [], set()
            for item in v:
                ct = normalizar_caminho(item, self._variaveis)
                if ct.chave + ":" + (ct.fluxo or "") not in vistos:
                    vistos.add(ct.chave + ":" + (ct.fluxo or ""))
                    cts.append(ct)
            return cts, [self._avaliar_caminho(f"{nome}[{i}]", ct, arg.papel) for i, ct in enumerate(cts)]

        if t == TipoArg.NOME:
            base = valores.get(arg.relativo_a or "")
            if not isinstance(base, CaminhoTextual):
                raise PropostaInvalida(f"'{nome}' depende de '{arg.relativo_a}'")
            if base.fluxo:
                raise PropostaInvalida("não é possível renomear um fluxo NTFS")
            limpo = self._validar_nome(nome, v, arg)
            destino = normalizar_caminho(base.pai.exibicao.rstrip("\\") + "\\" + limpo, {})
            if destino.raiz != base.raiz or destino.componentes[:-1] != base.componentes[:-1] \
                    or destino.fluxo:
                raise PropostaInvalida(f"'{nome}' precisa ser só um nome, na mesma pasta")
            return destino, [self._avaliar_caminho(nome, destino, arg.papel)]

        if t == TipoArg.PROCESSO:
            if type(v) is not int or not 0 <= v <= 0xFFFFFFFF:
                raise PropostaInvalida(f"'{nome}' precisa ser um PID (número inteiro)")
            return v, [self._avaliar_processo(nome, v)]

        if t == TipoArg.CHAVE_REGISTRO:
            chave = normalizar_chave_registro(v)
            return chave, [self._avaliar_chave(nome, chave, arg)]

        if t == TipoArg.TEXTO:
            return self._validar_texto(nome, v, arg), []

        if t == TipoArg.INTEIRO:
            if type(v) is not int:
                raise PropostaInvalida(f"'{nome}' precisa ser um número inteiro")
            if (arg.minimo is not None and v < arg.minimo) or (arg.maximo is not None and v > arg.maximo):
                raise PropostaInvalida(f"'{nome}' fora do intervalo permitido")
            return v, []

        if t == TipoArg.BOOLEANO:
            if type(v) is not bool:
                raise PropostaInvalida(f"'{nome}' precisa ser true ou false")
            return v, []

        if t == TipoArg.OPCAO:
            if isinstance(v, str):
                for op in arg.opcoes:
                    if op.casefold() == v.casefold():
                        return op, []
            raise PropostaInvalida(f"'{nome}' precisa ser um destes: {', '.join(arg.opcoes)}")

        if t == TipoArg.HASH:
            if not isinstance(v, str) or not _HASH.match(v):
                raise PropostaInvalida(f"'{nome}' precisa ser um hash MD5, SHA-1 ou SHA-256 em hexadecimal")
            return v.lower(), []

        if t == TipoArg.HOST:
            if not isinstance(v, str) or len(v) > 253:
                raise PropostaInvalida(f"'{nome}' precisa ser um domínio ou IP")
            try:
                return str(ipaddress.ip_address(v)), []
            except ValueError:
                if not _HOST.match(v):
                    raise PropostaInvalida(f"'{nome}' precisa ser um domínio ou IP") from None
                return v.lower(), []

        raise PropostaInvalida(f"tipo de argumento não suportado: {t}")  # pragma: no cover

    @staticmethod
    def _validar_texto(nome: str, v: Any, arg: ArgSpec) -> str:
        if not isinstance(v, str):
            raise PropostaInvalida(f"'{nome}' precisa ser texto")
        if len(v) > arg.max_tamanho:
            raise PropostaInvalida(f"'{nome}' longo demais (máximo {arg.max_tamanho})")
        permitidos = {"\n", "\r", "\t"} if arg.multilinha else set()
        for c in v:
            o = ord(c)
            if (o < 32 or 0x7F <= o <= 0x9F) and c not in permitidos:
                raise PropostaInvalida(f"'{nome}' contém caracteres de controle")
        try:
            v.encode("utf-16-le")
        except UnicodeEncodeError:
            raise PropostaInvalida(f"'{nome}' contém texto Unicode inválido") from None
        return v

    @staticmethod
    def _validar_nome(nome: str, v: Any, arg: ArgSpec) -> str:
        if not isinstance(v, str):
            raise PropostaInvalida(f"'{nome}' precisa ser texto")
        limpo = v.strip()
        if not limpo or len(limpo) > arg.max_tamanho:
            raise PropostaInvalida(f"'{nome}' vazio ou longo demais")
        if any(c in limpo for c in "\\/:") or limpo in (".", "..") or "%" in limpo:
            raise PropostaInvalida(f"'{nome}' precisa ser só um nome, sem barras, ':' ou '%'")
        return limpo

    # ---------------------------------------------------------- caminhos --
    def _avaliar_caminho(self, nome: str, ct: CaminhoTextual, papel: Efeito | None) -> AlvoAvaliado:
        assert papel is not None
        exibicao = texto_seguro(ct.exibicao + (f":{ct.fluxo}" if ct.fluxo else ""))
        avisos: list[str] = []
        ajustes: list[str] = []

        if ct.unc:
            # Nunca tocar caminhos de rede para "verificar": isso já seria um acesso à rede.
            loc = Localizacao(VOLUME_REDE, ct.exibicao[2:], ct.exibicao)
            res = Resolucao(existe=False, eh_pasta=False, objeto=loc, destinos=(loc,))
        else:
            try:
                res = self._sistema.resolver(ct)
            except Exception as e:  # noqa: BLE001
                loc = Localizacao("?", "\\".join(ct.componentes), ct.exibicao)
                res = Resolucao(existe=False, eh_pasta=False, objeto=loc, destinos=(loc,), certo=False,
                                avisos=(f"erro ao verificar o caminho ({type(e).__name__})",))

        efetivo = papel
        if papel == Efeito.CRIAR and res.existe:
            efetivo = Efeito.MODIFICAR
            ajustes.append("o destino já existe e seria sobrescrito")
        if ct.fluxo and papel != Efeito.LER:
            efetivo = Efeito.MODIFICAR
            ajustes.append("fluxo alternativo NTFS (altera o arquivo)")

        locs = [res.objeto] + [d for d in res.destinos if not d.igual_a(res.objeto)]
        zonas: list[tuple[Zona, str]] = []
        for loc in locs:
            zonas.extend(classificar_localizacao(loc, self._pastas, self._extras))
        if not res.certo:
            zonas.append((Zona.DESCONHECIDA, "não foi possível verificar o caminho por completo"))

        nivel = max(nivel_da_matriz(z, efetivo) for z, _ in zonas)
        motivos = list(ajustes)
        motivos += [m for z, m in zonas if nivel_da_matriz(z, efetivo) == nivel and nivel >= Nivel.CONFIRMACAO]

        if not ct.unc and res.objeto.exibicao.casefold() != ct.exibicao.casefold():
            avisos.append(f"{texto_seguro(ct.exibicao)} é, na verdade, {texto_seguro(res.objeto.exibicao)}")
        if res.eh_link and len(locs) > 1:
            avisos.append(f"{exibicao} é um link que aponta para {texto_seguro(locs[1].exibicao)}")
        elif len(locs) > 1:
            outros = ", ".join(texto_seguro(l.exibicao) for l in locs[1:4])
            avisos.append(f"{exibicao} é o mesmo arquivo que: {outros}")
        avisos.extend(texto_seguro(a) for a in res.avisos)

        itens, completa = 1, True
        if efetivo == Efeito.REMOVER and res.existe and res.eh_pasta and not res.eh_link:
            cont = self._sistema.contar_itens(ct, LIMITE_CONTAGEM)
            itens, completa = max(1, cont.itens), cont.completa
            if cont.links_internos:
                avisos.append(f"{exibicao} contém {cont.links_internos} link(s)/junction(s); "
                              "eles não serão seguidos")

        zonas_valores = _unicos(z.value for z, _ in zonas)
        requer_admin = efetivo != Efeito.LER and any(
            z in (Zona.PROGRAMAS, Zona.OUTRO_USUARIO) and m != MOTIVO_RAIZ_DO_SISTEMA for z, m in zonas)
        impressao = ("caminho", nome, tuple(l.chave() for l in locs), res.identidade, res.existe,
                     res.eh_link, ct.fluxo)
        return AlvoAvaliado(nome, "caminho", exibicao, efetivo, nivel, zonas_valores, _unicos(motivos),
                            _unicos(avisos), itens, completa, requer_admin, impressao)

    # --------------------------------------------------------- processos --
    def _avaliar_processo(self, nome: str, pid: int) -> AlvoAvaliado:
        def bloqueia(exib: str, motivo: str, impressao: tuple = ()) -> AlvoAvaliado:
            return AlvoAvaliado(nome, "processo", exib, Efeito.ENCERRAR_PROCESSO, Nivel.BLOQUEADO,
                                motivos=(motivo,), impressao=impressao or ("processo", pid))

        if pid in PIDS_DO_NUCLEO:
            return bloqueia(f"PID {pid}", "processo do núcleo do Windows")
        if pid in self._processos.pids_do_nomad():
            return bloqueia(f"PID {pid}", "é o próprio Nomad (ou o motor de IA dele)")
        info = self._processos.info(pid)
        if info is None:
            raise PropostaInvalida(f"o processo {pid} não existe (pode já ter sido encerrado)")

        exib = f"{texto_seguro(info.nome, 80) or '?'} (PID {pid})"
        impressao = ("processo", pid, info.criado_em, (info.executavel or "").casefold())
        if not info.nome:
            return bloqueia(exib, "não foi possível identificar o processo (provavelmente protegido do sistema)",
                            impressao)

        locs: list[Localizacao] = []
        if info.executavel:
            try:
                res = self._sistema.resolver(normalizar_caminho(info.executavel, {}))
                locs = [res.objeto, *res.destinos]
            except Exception:  # noqa: BLE001
                locs = []
        no_windows = any(l.dentro_de(self._pastas.windows) for l in locs)
        no_defender = any(l.dentro_de(d) for l in locs for d in self._pastas.defender)
        no_nomad = any(l.dentro_de(self._pastas.nomad) for l in locs)
        nome_cf = info.nome.casefold()

        if no_nomad:
            return bloqueia(exib, "executável do próprio Nomad", impressao)
        if nome_cf in PROCESSOS_CRITICOS and (not locs or no_windows):
            return bloqueia(exib, "processo essencial do Windows: encerrá-lo trava ou reinicia o PC", impressao)
        if nome_cf in PROCESSOS_DEFENDER and (not locs or no_defender or no_windows):
            return bloqueia(exib, "processo do Windows Defender (encerrá-lo = desligar a proteção)", impressao)
        if nome_cf in self._regras.processos_protegidos_extras:
            return bloqueia(exib, "processo protegido no regras.json", impressao)

        avisos = []
        if nome_cf == "svchost.exe" and no_windows:
            avisos.append(f"{exib} é um svchost.exe legítimo do Windows: encerrá-lo pode desligar "
                          "serviços importantes (internet, som, atualizações)")
        elif nome_cf in PROCESSOS_CRITICOS | PROCESSOS_DEFENDER | {"svchost.exe"}:
            avisos.append(f"{exib} usa o nome de um processo do Windows, mas está fora do lugar: "
                          "possível disfarce")
        return AlvoAvaliado(nome, "processo", exib, Efeito.ENCERRAR_PROCESSO, Nivel.CONFIRMACAO,
                            motivos=("encerrar um processo pede confirmação",), avisos=tuple(avisos),
                            impressao=impressao)

    # ---------------------------------------------------------- registro --
    @staticmethod
    def _avaliar_chave(nome: str, chave: str, arg: ArgSpec) -> AlvoAvaliado:
        exib = texto_seguro(chave)
        if not any(re.fullmatch(p, chave, re.IGNORECASE) for p in arg.chaves_permitidas):
            return AlvoAvaliado(nome, "registro", exib, Efeito.ALTERAR_SISTEMA, Nivel.BLOQUEADO,
                                motivos=("chave de registro fora das permitidas para esta ação",),
                                impressao=("registro", chave))
        return AlvoAvaliado(nome, "registro", exib, Efeito.ALTERAR_SISTEMA, Nivel.CONFIRMACAO,
                            motivos=("altera o registro do Windows",),
                            requer_admin=chave.startswith(("HKLM\\", "HKU\\")),
                            impressao=("registro", chave))

    # ------------------------------------------------------------ resumo --
    @staticmethod
    def _resumo(spec: AcaoSpec, valores: dict[str, Any]) -> str:
        def mostrar(v: Any) -> str:
            if isinstance(v, CaminhoTextual):
                return texto_seguro(v.exibicao + (f":{v.fluxo}" if v.fluxo else ""), 200)
            if isinstance(v, list):
                nomes = [mostrar(x) for x in v[:3]]
                resto = f" e mais {len(v) - 3}" if len(v) > 3 else ""
                return f"{len(v)} item(ns): " + ", ".join(nomes) + resto
            return texto_seguro(v, 120)

        return spec.resumo.format_map(_Valores({k: mostrar(v) for k, v in valores.items()}))
