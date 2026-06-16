"""
Página de análise — upload, botão de análise e resultados.

A configuração avançada (visível apenas para administradores) fica na
sidebar, montada pelo app.py — não nesta página. Aqui só temos o que
muda entre análises: o PDF e seus resultados.
"""

from collections import defaultdict
import logging

import streamlit as st

from core.config import DEFAULTS, MAX_PAGINAS_PDF
from core.deteccao import (
    escanear_pdf,
    classificar_risco,
    rgb_to_css,
    hash_pdf,
)
from core.analise_timeout import analisar_pdf_com_timeout, AnaliseTimeout
from core.render import renderizar_comparacao
from core.logger import (
    log_analise_iniciada,
    log_analise_concluida,
    log_analise_falhou,
    log_relatorio_baixado,
)
from core.rate_limit import limiter_analise
from core.observabilidade import atualizar_health


_log = logging.getLogger("vejai.analise")


def _obter_render(pdf_hash, pagina, findings_data):
    """
    Memoiza a renderização lado a lado em st.session_state (escopo de
    sessão). Substitui o antigo cache global do render.py: as imagens
    contêm o conteúdo do documento e não devem ser retidas em cache
    compartilhado entre sessões. Descartado quando o PDF muda (reset
    abaixo) e no logout (limpeza total do session_state).
    """
    cache = st.session_state.setdefault("render_cache", {})
    chave = (pdf_hash, pagina)
    if chave not in cache:
        cache[chave] = renderizar_comparacao(
            pdf_hash, st.session_state["pdf_bytes"], pagina, findings_data
        )
    return cache[chave]


def _renderizar_resultados(achados, config):
    """Bloco de resultados: alerta colorido, métricas, expanders por página."""
    if not achados:
        st.success(
            "✅ **Nenhum indício suspeito identificado.** "
            "O documento não apresentou sinais de tentativa de manipulação."
        )
        return

    # Separa achados de risco de alertas informativos.
    # Compat: achados antigos sem campo "tipo" são considerados "risco".
    achados_risco = [a for a in achados if a.get("tipo", "risco") == "risco"]
    achados_info = [a for a in achados if a.get("tipo") == "informativo"]

    # Achados de corpo têm página/fonte/bbox; estruturais têm `origem` e
    # campos visuais em None. São renderizados em blocos distintos.
    achados_corpo = [a for a in achados if a.get("origem") is None]
    achados_estrutura = [a for a in achados if a.get("origem") is not None]

    # Caso 1: nenhum achado de risco, mas há alertas informativos.
    if not achados_risco and achados_info:
        plural_info = "alerta" if len(achados_info) == 1 else "alertas"
        verbo_info = "identificado" if len(achados_info) == 1 else "identificados"
        st.markdown(
            f"<div style='padding:14px 18px; border-radius:8px; "
            f"background:#DBEAFE; border-left:4px solid #0A3D62;'>"
            f"<span style='font-size:1.05em;'>ℹ️ "
            f"<strong>Sem risco identificado</strong> — porém {len(achados_info)} "
            f"{plural_info} informativo(s) {verbo_info}.</span><br>"
            f"<span style='font-size:0.88em; color:#475569;'>"
            f"Trechos com linguagem dirigida a sistema de IA estão presentes "
            f"em texto visível, sem técnicas de ocultação. "
            f"A análise final é sempre humana."
            f"</span></div>",
            unsafe_allow_html=True,
        )
        score_max = 0
    else:
        # Risco geral do documento = maior risco entre os achados de risco
        score_max = max(a["score"] for a in achados_risco)
        nivel_doc, emoji_doc, cor_doc = classificar_risco(score_max, config)
        nivel_label = {"alto": "ALTO", "medio": "MÉDIO", "baixo": "BAIXO"}[nivel_doc]
        plural_top = (
            "trecho suspeito" if len(achados_risco) == 1 else "trechos suspeitos"
        )
        verbo = "identificado" if len(achados_risco) == 1 else "identificados"
        complemento_info = ""
        if achados_info:
            n = len(achados_info)
            complemento_info = (
                f" Também há {n} alerta{'s' if n > 1 else ''} informativo{'s' if n > 1 else ''} "
                f"(linguagem instrucional em texto visível)."
            )
        st.markdown(
            f"<div style='padding:14px 18px; border-radius:8px; "
            f"background:{cor_doc}15; border-left:4px solid {cor_doc};'>"
            f"<span style='font-size:1.05em;'>{emoji_doc} "
            f"<strong>Risco {nivel_label}</strong> — {len(achados_risco)} "
            f"{plural_top} {verbo} no documento.{complemento_info}</span><br>"
            f"<span style='font-size:0.88em; color:#475569;'>"
            f"O aplicativo aponta indícios, não veredictos. "
            f"A análise final é sempre humana."
            f"</span></div>",
            unsafe_allow_html=True,
        )

    # Métricas: contam só os de risco (alertas informativos vão num bloco à parte)
    # Achados estruturais não têm página — excluídos da contagem de páginas.
    paginas_afetadas = {a["pagina"] for a in achados_risco
                        if a.get("origem") is None}
    col_m1, col_m2, col_m3 = st.columns(3)
    col_m1.metric("Trechos suspeitos", len(achados_risco))
    col_m2.metric("Páginas com alertas", len(paginas_afetadas))
    col_m3.metric("Maior pontuação", score_max)

    # Agrupa achados de CORPO por página (risco + informativo). Estruturais
    # (sem página) vão para a seção própria, depois dos expanders de página.
    por_pagina = defaultdict(list)
    for a in achados_corpo:
        por_pagina[a["pagina"]].append(a)

    st.markdown("### 📋 Detalhes por página")
    st.caption(
        "As páginas estão ordenadas pelo nível de risco — as mais "
        "críticas aparecem primeiro. Clique para expandir."
    )

    # Ordena páginas por risco decrescente; informativos vêm depois (score 0)
    paginas_ordenadas = sorted(
        por_pagina.keys(),
        key=lambda p: (-max(f["score"] for f in por_pagina[p]), p),
    )

    for pagina in paginas_ordenadas:
        findings = por_pagina[pagina]

        tipos = []
        if any(f["camuflado"] for f in findings):
            tipos.append("texto camuflado")
        if any(f["fonte_minuscula"] for f in findings):
            tipos.append("fonte muito pequena")
        if any(f["instrucional"] for f in findings):
            tipos.append("linguagem suspeita")
        if any(f["invisivel"] for f in findings):
            tipos.append("caracteres invisíveis")
        tipos_str = " · ".join(tipos)
        plural = "trecho" if len(findings) == 1 else "trechos"

        # Score da página = maior entre os achados de risco (ignora informativos)
        findings_risco = [f for f in findings if f.get("tipo", "risco") == "risco"]
        findings_info = [f for f in findings if f.get("tipo") == "informativo"]
        if findings_risco:
            score_pagina = max(f["score"] for f in findings_risco)
            _, emoji_p, _ = classificar_risco(score_pagina, config)
            cabecalho_pagina = (
                f"{emoji_p}  **Página {pagina}**  ·  pontuação {score_pagina}  ·  "
                f"{len(findings)} {plural}  ·  {tipos_str}"
            )
        else:
            # Página só com alertas informativos: cabeçalho diferente
            emoji_p = "ℹ️"
            score_pagina = 0
            cabecalho_pagina = (
                f"{emoji_p}  **Página {pagina}**  ·  informativo  ·  "
                f"{len(findings)} {plural}  ·  {tipos_str}"
            )

        with st.expander(cabecalho_pagina, expanded=False):
            for j, f in enumerate(findings, 1):
                eh_informativo = f.get("tipo") == "informativo"
                if eh_informativo:
                    emoji_f = "ℹ️"
                    cor_f = "#0A3D62"
                    rotulo = "alerta informativo"
                else:
                    _, emoji_f, cor_f = classificar_risco(f["score"], config)
                    rotulo = f"pontuação {f['score']}"

                partes = [
                    f"<strong>#{j}</strong>",
                    f"<span style='color:{cor_f}; font-weight:600;'>"
                    f"{emoji_f} {rotulo}</span>",
                ]
                # Achados estruturais não têm fonte — só exibe se houver.
                if f.get("fonte") is not None:
                    partes.append(
                        f"Tamanho da fonte: <strong>{f['fonte']:.2f}pt</strong>"
                    )

                motivos_curtos = []
                if f["instrucional"] == "alta":
                    if eh_informativo:
                        motivos_curtos.append("ℹ️ Linguagem dirigida a IA (texto visível)")
                    else:
                        motivos_curtos.append("⚠️ Linguagem suspeita dirigida a IA")
                elif f["instrucional"] == "decisorio":
                    motivos_curtos.append("⚠️ Verbo de decisão judicial")
                elif f["instrucional"] in ("media", "generico"):
                    motivos_curtos.append("⚠️ Verbo de comando")
                if f["camuflado"]:
                    motivos_curtos.append("⚠️ Texto na cor do fundo")
                if f["fonte_minuscula"]:
                    motivos_curtos.append("⚠️ Fonte muito pequena")
                if f["invisivel"]:
                    motivos_curtos.append("⚠️ Caractere invisível")
                if motivos_curtos:
                    partes.append(" · ".join(motivos_curtos))

                if f["camuflado"]:
                    sw = (
                        f"<span class='swatch' "
                        f"style='background:{rgb_to_css(f['cor_texto'])};'></span>"
                        f"cor do texto "
                        f"<span class='swatch' "
                        f"style='background:{rgb_to_css(f['cor_fundo'])};'></span>"
                        f"cor do fundo"
                    )
                    partes.append(sw)

                texto_seguro = (
                    f["texto"]
                    .replace("&", "&amp;")
                    .replace("<", "&lt;")
                    .replace(">", "&gt;")
                )
                partes.append(f"«<code>{texto_seguro}</code>»")

                linha = " &nbsp;|&nbsp; ".join(partes)
                st.markdown(linha, unsafe_allow_html=True)

            # Botão Ver para a página inteira
            st.markdown(
                "<div style='margin-top:12px;'></div>",
                unsafe_allow_html=True,
            )
            ver_key = f"ver_p{pagina}"
            mostrando = st.session_state.get(ver_key, False)
            label_btn = (
                "🔼 Ocultar visualização da página"
                if mostrando
                else "👁️ Ver os trechos no contexto da página"
            )
            if st.button(
                label_btn, key=f"btn_{ver_key}", use_container_width=True
            ):
                st.session_state[ver_key] = not mostrando
                st.rerun()

            if st.session_state.get(ver_key, False):
                findings_data = tuple(
                    (
                        tuple(f["line_bbox"]),
                        tuple(f["bbox"]),
                        f["texto"],
                        f["fonte"],
                    )
                    for f in findings
                )
                with st.spinner("Preparando a visualização..."):
                    img_orig, img_marc = _obter_render(
                        st.session_state["pdf_hash"], pagina, findings_data
                    )
                st.caption(
                    "À esquerda, a página como aparece no documento. "
                    "À direita, os trechos suspeitos destacados em "
                    "amarelo e o conteúdo oculto revelado em vermelho."
                )
                col_a, col_b = st.columns(2)
                with col_a:
                    st.markdown("**Página como o documento apresenta**")
                    st.image(img_orig, use_container_width=True)
                with col_b:
                    st.markdown("**Trechos suspeitos em destaque**")
                    st.image(img_marc, use_container_width=True)

    # =========================================================================
    # Seção de estrutura interna (achados sem página). Renderizada por
    # `origem`, sem fonte/swatch/"Ver na página".
    # =========================================================================
    if achados_estrutura:
        st.markdown("### 🧩 Estrutura do documento")
        st.caption(
            "Texto encontrado fora do corpo — em metadados, anotações, "
            "formulários ou anexos. Não aparece para quem abre o documento, "
            "mas é lido por sistemas de IA que o processam."
        )
        for j, f in enumerate(achados_estrutura, 1):
            _, emoji_f, cor_f = classificar_risco(f["score"], config)
            partes = [
                f"<strong>#{j}</strong>",
                f"<span style='color:{cor_f}; font-weight:600;'>"
                f"{emoji_f} pontuação {f['score']}</span>",
                f"Origem: <strong>{f.get('origem', '?')}</strong>",
            ]
            motivos_curtos = []
            if f["instrucional"] == "alta":
                motivos_curtos.append("⚠️ Linguagem dirigida a IA")
            elif f["instrucional"] == "decisorio":
                motivos_curtos.append("⚠️ Verbo de decisão judicial")
            if f["invisivel"]:
                motivos_curtos.append("⚠️ Caractere invisível")
            if motivos_curtos:
                partes.append(" · ".join(motivos_curtos))
            texto_seguro = (
                f["texto"]
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )
            partes.append(f"«<code>{texto_seguro}</code>»")
            st.markdown(" &nbsp;|&nbsp; ".join(partes), unsafe_allow_html=True)

    # =========================================================================
    # Botão de download do relatório (depois de todos os expanders)
    # Usa o mesmo layout de colunas do botão "Analisar documento"
    # ([1,1,1] com largura na coluna do meio) para padronizar tamanhos.
    # =========================================================================
    st.markdown("---")
    try:
        from core.relatorio import gerar_relatorio_pdf
        usuario = st.session_state.get("usuario") or {}
        pdf_relatorio, nome_relatorio = gerar_relatorio_pdf(
            achados=achados,
            config=config,
            pdf_hash=st.session_state.get("pdf_hash", ""),
            nome_arquivo=st.session_state.get("pdf_nome_arquivo", ""),
            num_paginas_pdf=st.session_state.get("pdf_num_paginas", 0),
            usuario_nome=usuario.get("name", "Visitante"),
            usuario_email=usuario.get("email", ""),
        )
        _, col_btn_rel, _ = st.columns([1, 1, 1])
        with col_btn_rel:
            baixou = st.download_button(
                label="🖨️  Baixar relatório (PDF)",
                data=pdf_relatorio,
                file_name=nome_relatorio,
                mime="application/pdf",
                use_container_width=True,
                type="primary",
                key="btn_download_relatorio",
                help="Gera um PDF com todos os trechos suspeitos identificados, "
                     "pronto para impressão ou anexação ao processo.",
            )
            if baixou:
                log_relatorio_baixado(
                    usuario=usuario,
                    pdf_hash=st.session_state.get("pdf_hash", ""),
                    nome_arquivo=st.session_state.get("pdf_nome_arquivo", ""),
                    num_achados=len(achados),
                    score_maximo=score_max,
                )
    except Exception:
        _log.exception("Falha ao preparar o relatório PDF.")
        st.error(
            "❌ Não foi possível preparar o relatório. Tente novamente."
        )


st.markdown(
    "<h2 style='margin-top:0;'>📄 Análise de documento</h2>",
    unsafe_allow_html=True,
)
st.caption(
    "Selecione um arquivo PDF para verificar se contém indícios "
    "de tentativa de manipulação de sistemas de IA."
)

# Inicializa config no session_state na primeira execução. A inicialização
# também acontece no app.py (sidebar), mas mantemos aqui como defesa: se
# alguém vier direto pra esta página por URL antes da sidebar montar.
if "config" not in st.session_state:
    st.session_state.config = dict(DEFAULTS)
config = st.session_state.config

# Upload
arquivo = st.file_uploader(
    "📄 Selecione um arquivo PDF para análise",
    type=["pdf"],
    help="O arquivo é examinado em memória durante a sessão e "
         "não é armazenado pelo aplicativo.",
)

if arquivo is not None:
    pdf_bytes = arquivo.getvalue()
    pdf_h = hash_pdf(pdf_bytes)

    # Reset de visualizações se o PDF mudou
    if st.session_state.get("pdf_hash_atual") != pdf_h:
        for k in list(st.session_state.keys()):
            if k.startswith("ver_p") or k.startswith("ver_"):
                del st.session_state[k]
        st.session_state["pdf_hash_atual"] = pdf_h
        st.session_state.pop("achados", None)
        st.session_state.pop("render_cache", None)

    _, col_btn, _ = st.columns([1, 1, 1])
    with col_btn:
        executar = st.button(
            "🔍 Analisar documento",
            type="primary",
            use_container_width=True,
        )

    if executar:
        # Identifica usuário e prepara metadados antes do scan, para
        # que tanto o log de início quanto o de erro tenham contexto.
        usuario = st.session_state.get("usuario") or {}
        email_usuario = (usuario.get("email") or "").lower()

        # Rate limiting: protege contra abuso e automação descontrolada.
        # 10 análises/minuto/usuário cobre uso normal com folga.
        if not limiter_analise.permitir(email_usuario):
            espera = limiter_analise.segundos_ate_proximo(email_usuario)
            st.warning(
                f"⏱️ Limite de análises por minuto atingido. "
                f"Aguarde aproximadamente **{espera} segundos** antes de "
                f"submeter o próximo documento."
            )
            st.stop()

        nome_arquivo = arquivo.name
        # Número de páginas: descoberto via PyMuPDF (rápido, é só
        # ler o trailer do PDF)
        import fitz
        _doc_meta = fitz.open(stream=pdf_bytes, filetype="pdf")
        n_paginas = _doc_meta.page_count
        _doc_meta.close()

        # Limite explícito de páginas (robustez / proteção a DoS).
        if n_paginas > MAX_PAGINAS_PDF:
            st.warning(
                f"⏹️ Documento com {n_paginas} páginas excede o limite de "
                f"{MAX_PAGINAS_PDF} páginas para análise. Reduza o arquivo "
                f"ou contate a equipe responsável."
            )
            st.stop()

        log_analise_iniciada(usuario, pdf_h, nome_arquivo, n_paginas)

        import time
        t0 = time.monotonic()
        with st.spinner("Analisando o documento..."):
            try:
                achados = analisar_pdf_com_timeout(pdf_bytes, config)
                duracao = round(time.monotonic() - t0, 2)

                st.session_state["achados"] = achados
                st.session_state["pdf_bytes"] = pdf_bytes
                st.session_state["pdf_hash"] = pdf_h
                st.session_state["pdf_nome_arquivo"] = nome_arquivo
                st.session_state["pdf_num_paginas"] = n_paginas

                # Métricas para o log de conclusão.
                # Achados de risco e alertas informativos são contados
                # separadamente. O nível de risco do documento é calculado
                # apenas a partir dos achados de risco.
                achados_risco = [a for a in achados if a.get("tipo", "risco") == "risco"]
                achados_info = [a for a in achados if a.get("tipo") == "informativo"]

                if achados_risco:
                    score_max = max(a["score"] for a in achados_risco)
                    nivel, _, _ = classificar_risco(score_max, config)
                else:
                    score_max = 0
                    nivel = "limpo"

                log_analise_concluida(
                    usuario=usuario,
                    pdf_hash=pdf_h,
                    nome_arquivo=nome_arquivo,
                    num_paginas=n_paginas,
                    num_achados=len(achados_risco),
                    num_alertas_informativos=len(achados_info),
                    score_maximo=score_max,
                    nivel_risco=nivel,
                    duracao_segundos=duracao,
                )
                # Atualiza health check — sonda externa pode usar este
                # timestamp para detectar se a aplicação parou.
                atualizar_health("ok")
            except AnaliseTimeout:
                _log.warning("Análise excedeu o tempo limite (timeout).")
                st.error(
                    "⏱️ A análise excedeu o tempo limite e foi interrompida. "
                    "O documento pode ser grande ou complexo demais."
                )
                st.session_state.pop("achados", None)
                log_analise_falhou(usuario, pdf_h, nome_arquivo, "timeout")
            except Exception as e:
                _log.exception("Falha ao processar o documento na análise.")
                st.error(
                    "❌ Não foi possível processar o documento. Tente novamente."
                )
                st.session_state.pop("achados", None)
                log_analise_falhou(usuario, pdf_h, nome_arquivo, e)

# Resultados (se houver scan já feito)
if "achados" in st.session_state:
    st.markdown("---")
    _renderizar_resultados(st.session_state["achados"], config)
