"""
Renderização lado a lado da página (original × marcada).

Estratégia: highlight amarelo translúcido sobre line_bbox + texto
camuflado revelado em vermelho na posição exata do span_bbox.
"""

import fitz


def renderizar_comparacao(pdf_hash, _pdf_bytes, pagina_num, findings_data):
    """
    Renderiza página em duas versões: (original, marcada).

    IMPORTANTE (privacidade/LGPD): esta função NÃO é mais cacheada
    globalmente. As imagens renderizadas contêm o conteúdo do documento;
    mantê-las em cache global compartilhado entre sessões é inadequado para
    documentos sensíveis (poderiam ser retidas fora da sessão, sem ttl). O
    chamador (paginas/analise.py) deve memoizar o resultado em
    st.session_state, escopado à sessão do usuário e descartado ao final.

    `pdf_hash` é mantido na assinatura por compatibilidade (era a antiga
    chave de cache); `_pdf_bytes` continua com underscore por convenção.
    `findings_data`: tupla de (line_bbox, span_bbox, texto, fonte) — um
    item por achado da página.

    Estratégia (highlight + reveal in-place):
      Camada 1 (HIGHLIGHT): retângulo amarelo translúcido sobre line_bbox.
      Funciona como marca-texto: chama atenção sem precisar de
      alinhamento pixel-perfect.

      Camada 2 (REVEAL): texto camuflado re-renderizado em vermelho na
      posição EXATA do span_bbox. Coloca o vermelho exatamente em cima
      do branco/camuflado original.
    """
    doc = fitz.open(stream=_pdf_bytes, filetype="pdf")
    page = doc[pagina_num - 1]
    matrix = fitz.Matrix(1.6, 1.6)  # zoom ~150 dpi

    # 1. Página original
    pix_orig = page.get_pixmap(matrix=matrix)
    img_orig = pix_orig.tobytes("png")

    # 2a. Camada de HIGHLIGHT (uma faixa amarela por line_bbox único)
    line_bboxes_vistos = set()
    for line_bbox, _span_bbox, _texto, _fonte in findings_data:
        bb = tuple(line_bbox)
        if bb in line_bboxes_vistos:
            continue
        line_bboxes_vistos.add(bb)
        page.draw_rect(
            fitz.Rect(line_bbox),
            color=None,
            fill=(1, 0.92, 0.3),
            fill_opacity=0.5,
            overlay=True,
        )

    # 2b. Camada de REVEAL (texto vermelho na posição exata do span)
    for _line_bbox, span_bbox, texto, fonte in findings_data:
        x0, y0, x1, y1 = span_bbox
        baseline = y1 - (y1 - y0) * 0.2
        try:
            page.insert_text(
                (x0, baseline),
                texto,
                fontsize=fonte,
                color=(0.85, 0, 0),
                overlay=True,
            )
        except Exception:
            # Caracteres fora do Latin-1 podem falhar — ignora
            pass

    pix_marc = page.get_pixmap(matrix=matrix)
    img_marc = pix_marc.tobytes("png")

    doc.close()
    return img_orig, img_marc
