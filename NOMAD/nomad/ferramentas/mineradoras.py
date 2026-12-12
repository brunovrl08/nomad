"""
Detector de mineradoras de criptomoeda (somente leitura).

Observa os processos por alguns segundos e procura:
- uso alto e contínuo de CPU ou GPU (pior ainda com o PC parado);
- nomes e linhas de comando de mineradores conhecidos;
- conexões para portas comuns de pools de mineração (3333, 4444, 5555, 14444...);
- programas sem assinatura rodando de pastas temporárias ou do AppData;
- nomes que imitam processos do Windows.
Também lembra que muitas mineradoras param quando o Gerenciador de Tarefas
abre ou quando o usuário mexe no PC: "nada encontrado agora" não garante
que o PC esteja limpo.
"""
from __future__ import annotations

from ..normalizacao import texto_seguro
from .coleta import Coletor
from .processos import linha_resumida
from .sinais import sinais_do_processo

SEGUNDOS_PADRAO = 5
_SINAIS_DE_MINERACAO = {"minerador_conhecido", "comando_de_mineracao", "porta_mineracao"}
_SINAIS_DE_USO = {"cpu_alta", "cpu_alta_ocioso", "gpu_alta", "gpu_alta_ocioso"}
_SINAIS_DE_DISFARCE = {"sem_assinatura_pasta_usuario", "nome_imitando", "nome_do_windows_fora_do_lugar",
                       "assinatura_invalida", "sem_assinatura"}


def verificar(coletor: Coletor, segundos: int | None = None) -> str:
    segundos = max(3, min(int(segundos or SEGUNDOS_PADRAO), 30))
    a = coletor.amostrar(float(segundos))
    achados = []
    for p in a.processos:
        sinais = sinais_do_processo(p, a, coletor.pasta_windows)
        codigos = {s.codigo for s in sinais}
        mineracao = codigos & _SINAIS_DE_MINERACAO
        uso = codigos & _SINAIS_DE_USO
        disfarce = codigos & _SINAIS_DE_DISFARCE
        if mineracao:
            nivel = "PROVÁVEL MINERADORA" if (uso or len(mineracao) >= 2 or disfarce) else "SUSPEITO"
        elif uso and disfarce - {"sem_assinatura"}:
            nivel = "SUSPEITO"
        elif uso and disfarce:
            nivel = "ATENÇÃO"
        else:
            continue
        ordem = {"PROVÁVEL MINERADORA": 0, "SUSPEITO": 1, "ATENÇÃO": 2}[nivel]
        achados.append((ordem, -p.cpu - (p.gpu or 0), nivel, p, sinais))
    achados.sort(key=lambda x: (x[0], x[1]))

    linhas = [f"Verificação de mineradoras: {len(a.processos)} processos observados por {a.segundos:.0f} s."]
    gpu_top = max((p for p in a.processos if p.gpu is not None), key=lambda p: p.gpu or 0, default=None)
    resumo = f"CPU total {a.cpu_total:.0f}%"
    if a.gpu_medida and gpu_top is not None and (gpu_top.gpu or 0) >= 1:
        resumo += f" · maior uso de GPU: {gpu_top.gpu:.0f}% ({texto_seguro(gpu_top.nome, 60)})"
    if a.ocioso_s is not None:
        resumo += f" · usuário sem mexer no PC há {a.ocioso_s / 60:.0f} min" if a.ocioso_s >= 60 else \
            " · usuário usando o PC agora"
    linhas.append(resumo)
    if achados:
        linhas.append(f"{len(achados)} processo(s) com sinais de mineração:")
        for _, _, nivel, p, sinais in achados:
            linhas.append(f"[{nivel}] " + linha_resumida(p))
            for s in sinais:
                linhas.append(f"    - {'[forte] ' if s.forte else ''}{s.texto}")
        linhas.append("Isto são indícios, não confirmação: a confirmação vem com antivírus/VirusTotal (Etapa 10).")
    else:
        linhas.append("Nenhum sinal de mineradora encontrado agora.")
        if a.ocioso_s is not None and a.ocioso_s < 60:
            linhas.append("Observação: muitas mineradoras só trabalham com o PC parado. Para um teste mais forte, "
                          "rode de novo e não mexa no mouse/teclado durante a verificação.")
    for aviso in a.avisos:
        linhas.append(f"Aviso: {aviso}")
    return "\n".join(linhas)
