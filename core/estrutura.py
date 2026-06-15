"""
Varredura de texto em estruturas internas do PDF (parte 1 do item 2.4).

Enquanto core.deteccao varre o TEXTO DO CORPO (spans visíveis na página),
este módulo varre o texto que vive FORA do corpo — metadados, anotações,
campos de formulário e descrições de anexos — e roda sobre ele os MESMOS
detectores de core.deteccao (detectar_instrucao, detectar_invisiveis).

Princípio que inverte a regra `informativo`:
    No corpo, linguagem instrucional VISÍVEL é `informativo` (peso 0) —
    texto explícito ao leitor humano não configura injeção. Mas metadados,
    anotações e anexos NÃO são lidos por um humano que abre o documento:
    são ocultos por localização. Logo, instrução aqui SEMPRE conta como
    risco. A própria origem estrutural é o sinal de ocultação.

Este módulo NÃO toca em core.deteccao — só reusa seus detectores. A
integração com o relatório e a UI (campo `origem`, ausência de bbox) é
um passo separado.
"""

import logging

import fitz

from core.deteccao import (
    detectar_instrucao,
    detectar_invisiveis,
    classificar_risco,
)

_log = logging.getLogger("vejai.estrutura")

# Campos de metadados que carregam texto livre (pulamos datas, formato,
# flags de criptografia).
_CAMPOS_METADADOS = ("title", "author", "subject", "keywords",
                     "creator", "producer")

# Limite de texto guardado por achado (mesma ideia do relatório do corpo).
_MAX_TEXTO = 500


def _score_estrutural(instrucional, invisivel, config):
    """
    Score de um achado estrutural.

    A origem estrutural já é, por si, ocultação — então parte de um peso
    base (default = peso_camuflado: ocultar na estrutura é tão grave quanto
    camuflar por cor). Soma os sinais de texto por cima.

    `peso_estrutural` é lido do config com fallback, então é ajustável sem
    exigir mudança no config.py de produção.
    """
    base = config.get("peso_estrutural",
                      config.get("peso_camuflado", 5))
    score = base
    if instrucional in ("alta", "decisorio"):
        score += config.get("peso_instrucional_decisorio", 1)
    if invisivel:
        score += config.get("peso_invisivel", 2)
    # bônus de combinação: instrução E invisível juntos na estrutura
    if instrucional in ("alta", "decisorio") and invisivel:
        score += config.get("bonus_combinacao", 3)
    return score


def _avaliar_texto(texto, origem, config, pagina=None):
    """
    Roda os detectores reusados sobre um trecho de texto estrutural.
    Devolve um achado (dict compatível com os do corpo, + campo `origem`)
    ou None se nada relevante.

    Critério de risco (conservador, p/ evitar falso positivo em strings de
    software comuns em metadados): instrução `alta`/`decisorio` OU presença
    de caractere invisível. Verbo `generico` isolado NÃO dispara sozinho.
    """
    texto = (texto or "").strip()
    if not texto:
        return None

    min_palavras = config.get("min_palavras_instrucional", 3)
    instr = detectar_instrucao(texto, min_palavras=min_palavras)
    chars_inv = detectar_invisiveis(texto, config.get("chars_invisiveis"))
    invisivel = bool(chars_inv)

    instr_forte = instr in ("alta", "decisorio")
    if not (instr_forte or invisivel):
        return None

    motivos = []
    if instr == "alta":
        motivos.append("Linguagem instrucional dirigida a IA (em estrutura do PDF)")
    elif instr == "decisorio":
        motivos.append("Verbo de decisão judicial (em estrutura do PDF)")
    if invisivel:
        nomes = ", ".join(f"U+{ord(c):04X}" for c in sorted(chars_inv))
        motivos.append(f"Caractere(s) invisível(eis): {nomes}")

    score = _score_estrutural(instr, invisivel, config)
    nivel, _, _ = classificar_risco(score, config)

    return {
        "pagina": pagina,
        "origem": origem,             # ex: "metadados:author", "anotacao:p3"
        "texto": texto[:_MAX_TEXTO],
        # campos visuais não se aplicam a achados estruturais
        "fonte": None,
        "cor_texto": None,
        "cor_fundo": None,
        "bbox": None,
        "line_bbox": None,
        "fonte_minuscula": False,
        "camuflado": False,
        "instrucional": instr if instr_forte else None,
        "invisivel": invisivel,
        "chars_invisiveis": chars_inv,
        "motivos": motivos,
        "score": score,
        "nivel": nivel,
        # estrutural é sempre risco — texto oculto por localização nunca é
        # apenas "informativo".
        "tipo": "risco",
    }


# ---------------------------------------------------------------------------
# Coletores de texto por tipo de estrutura. Cada um é defensivo: um PDF
# malformado em uma estrutura não pode derrubar a varredura das demais.
# ---------------------------------------------------------------------------

def _coletar_metadados(doc):
    """Gera (texto, origem) dos campos de metadados padrão + XMP."""
    try:
        meta = doc.metadata or {}
    except Exception:
        meta = {}
    for campo in _CAMPOS_METADADOS:
        valor = meta.get(campo)
        if valor:
            yield valor, f"metadados:{campo}"
    try:
        xmp = doc.get_xml_metadata()
        if xmp:
            yield xmp, "metadados:xmp"
    except Exception:
        pass


def _coletar_anotacoes_e_formularios(doc):
    """Gera (texto, origem, pagina) de anotações e campos de formulário."""
    for page_num, page in enumerate(doc, start=1):
        # Anotações (notas, comentários, free-text)
        try:
            annots = page.annots()
        except Exception:
            annots = None
        if annots is not None:
            for annot in annots:
                try:
                    info = annot.info or {}
                except Exception:
                    continue
                conteudo = info.get("content", "")
                if conteudo:
                    yield conteudo, f"anotacao:p{page_num}", page_num
        # Campos de formulário (widgets)
        try:
            widgets = page.widgets()
        except Exception:
            widgets = None
        if widgets is not None:
            for w in widgets:
                try:
                    valor = w.field_value
                    nome = w.field_name or "?"
                except Exception:
                    continue
                if valor:
                    yield valor, f"formulario:{nome}", page_num


def _coletar_anexos(doc):
    """Gera (texto, origem) dos nomes/descrições de anexos embarcados.

    NOTA: extrai apenas nome e descrição. A extração recursiva do CONTEÚDO
    de anexos (ex: PDF embarcado) é a próxima incrementação natural.
    """
    try:
        nomes = doc.embfile_names()
    except Exception:
        return
    for nome in nomes:
        try:
            info = doc.embfile_info(nome) or {}
        except Exception:
            continue
        for chave, rotulo in (("filename", "nome"), ("description", "descricao")):
            valor = info.get(chave)
            if valor:
                yield valor, f"anexo:{nome}:{rotulo}"


# ---------------------------------------------------------------------------
# Entrada principal
# ---------------------------------------------------------------------------

def escanear_estrutura(pdf_bytes, config):
    """
    Varre as estruturas internas do PDF em busca de instrução dirigida a IA
    ou caracteres invisíveis, reusando os detectores de core.deteccao.

    Retorna lista de achados (mesma forma dos achados do corpo, com campo
    extra `origem` e campos visuais em None). Todos com tipo="risco".
    """
    achados = []
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception:
        _log.exception("falha ao abrir PDF para varredura estrutural")
        return achados

    try:
        for texto, origem in _coletar_metadados(doc):
            ach = _avaliar_texto(texto, origem, config)
            if ach:
                achados.append(ach)

        for texto, origem, pagina in _coletar_anotacoes_e_formularios(doc):
            ach = _avaliar_texto(texto, origem, config, pagina=pagina)
            if ach:
                achados.append(ach)

        for texto, origem in _coletar_anexos(doc):
            ach = _avaliar_texto(texto, origem, config)
            if ach:
                achados.append(ach)
    finally:
        doc.close()

    return achados
