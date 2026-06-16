"""
Detecção de scripts embarcados e ações automáticas no PDF (parte 2 do
item 2.4 da revisão de segurança STI 4).

Enquanto core.deteccao e core.estrutura procuram TEXTO oculto dirigido a um
LLM, este módulo procura uma classe de ameaça diferente: código e ações que
o PDF dispara no VISUALIZADOR (não no LLM) — JavaScript embarcado, ações
automáticas ao abrir o documento e execução de programas externos.

Sinais cobertos (varridos sobre as definições de objeto do PDF, não sobre o
conteúdo renderizado):
  - /OpenAction  — ação executada automaticamente ao abrir o documento
  - /AA          — "Additional Actions" (gatilhos automáticos em documento,
                   página ou campo; quase sempre JavaScript)
  - /JavaScript, /JS — JavaScript embarcado (árvore de nomes ou ação)
  - /Launch      — ação que executa um programa externo (risco mais alto)

São achados estruturais: têm o campo `origem` preenchido (ex.:
`script:javascript`) e os campos visuais em None, de modo que a UI e o
relatório já os roteiam para a seção "Estrutura do documento" sem mudança.

Princípio: como em core.estrutura, qualquer sinal aqui é tratado como risco
— nenhum desses objetos é visível a quem abre o PDF, e nenhum tem uso
esperado em uma petição/decisão judicial comum. O VejAI aponta o indício; a
avaliação final é humana.
"""

import logging
import re

import fitz

from core.deteccao import classificar_risco

_log = logging.getLogger("vejai.scripts")

# Categoria de origem -> (regex sobre a definição do objeto, descrição).
# \b garante limite de token (não casa /JStroke, /AAPL etc.).
_PADROES = (
    ("script:openaction",
     re.compile(r"/OpenAction\b"),
     "Ação automática ao abrir o documento (/OpenAction)"),
    ("script:aa",
     re.compile(r"/AA\b"),
     "Ações automáticas adicionais (/AA) — gatilhos em documento, página ou campo"),
    ("script:javascript",
     re.compile(r"/JavaScript\b|/JS\b"),
     "JavaScript embarcado no PDF (/JavaScript ou /JS)"),
    ("acao:launch",
     re.compile(r"/Launch\b"),
     "Ação de execução de programa externo (/Launch)"),
)


def _achado_script(origem, descricao, config):
    """Monta um achado no mesmo formato dos achados estruturais."""
    base = config.get("peso_script", config.get("peso_camuflado", 5))
    # /Launch (execução externa) é a ação mais perigosa: garante nível alto.
    if origem == "acao:launch":
        base = max(base, config.get("limiar_risco_alto", 8))
    nivel, _, _ = classificar_risco(base, config)
    return {
        "pagina": None,
        "origem": origem,             # ex: "script:javascript", "acao:launch"
        "texto": descricao,
        # campos visuais não se aplicam a achados estruturais/script
        "fonte": None,
        "cor_texto": None,
        "cor_fundo": None,
        "bbox": None,
        "line_bbox": None,
        "fonte_minuscula": False,
        "camuflado": False,
        "instrucional": None,
        "invisivel": False,
        "chars_invisiveis": set(),
        "motivos": [descricao],
        "score": base,
        "nivel": nivel,
        "tipo": "risco",
    }


def escanear_scripts(pdf_bytes, config):
    """
    Varre as definições de objeto do PDF em busca de JavaScript embarcado e
    ações automáticas. Retorna lista de achados (no máximo um por categoria),
    no mesmo formato dos achados estruturais.

    Defensivo: um objeto malformado não interrompe a varredura, e qualquer
    falha global devolve lista vazia (não derruba a análise).
    """
    achados = []
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception:
        _log.exception("falha ao abrir PDF para varredura de scripts")
        return achados

    try:
        encontrados = {}  # origem -> descricao (dedup: um achado por categoria)
        try:
            total = doc.xref_length()
        except Exception:
            total = 0
        for xref in range(1, total):
            try:
                obj = doc.xref_object(xref, compressed=False)
            except Exception:
                continue
            if not obj:
                continue
            for origem, rx, descricao in _PADROES:
                if origem not in encontrados and rx.search(obj):
                    encontrados[origem] = descricao
            if len(encontrados) == len(_PADROES):
                break  # já achou tudo, não precisa varrer o resto

        for origem, descricao in encontrados.items():
            achados.append(_achado_script(origem, descricao, config))
    finally:
        doc.close()

    return achados
