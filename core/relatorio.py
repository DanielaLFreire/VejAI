"""
Geração do relatório de análise em PDF.

Layout institucional: capa com identificação do documento analisado +
metadados, página de sumário com classificação geral e métricas, e
páginas de detalhamento com cada trecho suspeito encontrado.

O relatório é gerado dinamicamente em memória — não persiste em disco
no servidor (o usuário baixa via st.download_button).
"""

from datetime import datetime
from io import BytesIO

import fitz

from core.deteccao import classificar_risco


# Paleta institucional
AZUL_TJ = (0.05, 0.25, 0.40)
CINZA_BORDA = (0.7, 0.7, 0.7)
CINZA_TEXTO = (0.4, 0.4, 0.4)
CINZA_FUNDO = (0.95, 0.95, 0.97)

A4_W, A4_H = 595, 842
MARGEM_LATERAL = 50
MARGEM_TOPO = 50


def _desenhar_cabecalho(page):
    """Faixa azul institucional no topo de cada página do relatório."""
    page.draw_rect(
        fitz.Rect(0, 0, A4_W, 60),
        color=AZUL_TJ, fill=AZUL_TJ,
    )
    page.insert_text(
        (MARGEM_LATERAL, 25),
        "VejAI — Relatório de Análise",
        fontsize=12, color=(1, 1, 1), fontname="hebo",
    )
    page.insert_text(
        (MARGEM_LATERAL, 42),
        "Detector de manipulação em documentos PDF",
        fontsize=8, color=(0.85, 0.9, 1.0),
    )


def _desenhar_rodape(page, pag_atual, pag_total, gerado_em):
    """Rodapé com paginação e timestamp."""
    page.draw_line(
        fitz.Point(MARGEM_LATERAL, A4_H - 40),
        fitz.Point(A4_W - MARGEM_LATERAL, A4_H - 40),
        color=CINZA_BORDA, width=0.3,
    )
    page.insert_text(
        (MARGEM_LATERAL, A4_H - 25),
        f"Gerado em {gerado_em}",
        fontsize=7, color=CINZA_TEXTO,
    )
    page.insert_text(
        (A4_W - 90, A4_H - 25),
        f"Página {pag_atual} de {pag_total}",
        fontsize=7, color=CINZA_TEXTO,
    )


def _quebrar_texto(texto, largura_max_chars=85):
    """Quebra texto em linhas sem cortar palavras."""
    if not texto:
        return [""]
    palavras = texto.split(" ")
    linhas = []
    linha_atual = ""
    for palavra in palavras:
        if len(linha_atual) + len(palavra) + 1 > largura_max_chars:
            if linha_atual:
                linhas.append(linha_atual)
            linha_atual = palavra
        else:
            linha_atual = (linha_atual + " " + palavra).strip()
    if linha_atual:
        linhas.append(linha_atual)
    return linhas or [""]


def _texto_seguro(texto, max_len=200):
    """Trunca e remove caracteres invisíveis para exibição no relatório.

    Os caracteres invisíveis ficam registrados nos motivos do achado, não
    precisam aparecer aqui — incluí-los quebraria o texto no PDF.
    """
    from core.deteccao import CHARS_INVISIVEIS
    limpo = "".join(c if c not in CHARS_INVISIVEIS else "·" for c in texto)
    if len(limpo) > max_len:
        limpo = limpo[: max_len - 3] + "..."
    return limpo


def gerar_relatorio_pdf(
    achados, config,
    pdf_hash, nome_arquivo, num_paginas_pdf,
    usuario_nome, usuario_email,
):
    """
    Gera PDF do relatório de análise.

    Retorna bytes do PDF (para download via Streamlit) e um nome de
    arquivo sugerido.

    Parâmetros:
        achados: lista de findings retornada por escanear_pdf()
        config: dict de configuração usada na análise
        pdf_hash: hash SHA-256 do PDF analisado (rastreabilidade)
        nome_arquivo: nome original do PDF analisado
        num_paginas_pdf: número total de páginas do PDF analisado
        usuario_nome, usuario_email: identificação de quem analisou
    """
    doc = fitz.open()
    gerado_em = datetime.now().strftime("%d/%m/%Y às %H:%M:%S")

    # =========================================================================
    # CAPA + SUMÁRIO (página 1)
    # =========================================================================
    page = doc.new_page(width=A4_W, height=A4_H)
    _desenhar_cabecalho(page)

    y = 100

    # Título do relatório
    page.insert_text(
        (MARGEM_LATERAL, y),
        "Relatório de Análise de Documento",
        fontsize=16, color=(0, 0, 0), fontname="hebo",
    )
    y += 30

    # Bloco de identificação
    page.insert_text(
        (MARGEM_LATERAL, y),
        "Documento analisado",
        fontsize=10, color=AZUL_TJ, fontname="hebo",
    )
    y += 18
    metadados_doc = [
        ("Nome do arquivo:", nome_arquivo or "(não informado)"),
        ("Identificador (hash):", pdf_hash),
        ("Total de páginas:", str(num_paginas_pdf)),
        ("Analisado em:", gerado_em),
        ("Por:", f"{usuario_nome} <{usuario_email}>"),
    ]
    for rotulo, valor in metadados_doc:
        page.insert_text((MARGEM_LATERAL, y), rotulo,
                         fontsize=9, color=CINZA_TEXTO)
        page.insert_text((MARGEM_LATERAL + 130, y), str(valor)[:80],
                         fontsize=9, color=(0.1, 0.1, 0.1))
        y += 14

    y += 25

    # Separa achados de risco de alertas informativos.
    # Compat: achados antigos sem "tipo" são tratados como "risco".
    achados_risco = [a for a in achados if a.get("tipo", "risco") == "risco"]
    achados_info = [a for a in achados if a.get("tipo") == "informativo"]

    # Bloco de resultado geral
    if not achados:
        page.draw_rect(
            fitz.Rect(MARGEM_LATERAL, y, A4_W - MARGEM_LATERAL, y + 70),
            color=(0.85, 0.95, 0.85), fill=(0.85, 0.95, 0.85),
        )
        page.insert_text(
            (MARGEM_LATERAL + 15, y + 25),
            "RESULTADO DA ANÁLISE",
            fontsize=10, color=(0.0, 0.4, 0.1), fontname="hebo",
        )
        page.insert_text(
            (MARGEM_LATERAL + 15, y + 45),
            "Nenhum indício suspeito identificado.",
            fontsize=12, color=(0.0, 0.4, 0.1), fontname="hebo",
        )
        page.insert_text(
            (MARGEM_LATERAL + 15, y + 60),
            "O documento não apresentou sinais de tentativa de manipulação.",
            fontsize=9, color=(0.1, 0.3, 0.1),
        )
        y += 90
    elif not achados_risco and achados_info:
        # Caso especial: só há alertas informativos (linguagem instrucional
        # em texto visível). Bloco em azul, sem classificação de risco.
        cor_bg_info = (0.86, 0.92, 0.98)
        cor_fg_info = (0.04, 0.24, 0.39)
        page.draw_rect(
            fitz.Rect(MARGEM_LATERAL, y, A4_W - MARGEM_LATERAL, y + 80),
            color=cor_bg_info, fill=cor_bg_info,
        )
        page.insert_text(
            (MARGEM_LATERAL + 15, y + 25),
            "RESULTADO DA ANÁLISE",
            fontsize=10, color=cor_fg_info, fontname="hebo",
        )
        page.insert_text(
            (MARGEM_LATERAL + 15, y + 50),
            "SEM RISCO IDENTIFICADO",
            fontsize=16, color=cor_fg_info, fontname="hebo",
        )
        plural_info = "alerta informativo" if len(achados_info) == 1 else "alertas informativos"
        page.insert_text(
            (MARGEM_LATERAL + 15, y + 68),
            f"{len(achados_info)} {plural_info} (linguagem instrucional em texto visível)",
            fontsize=10, color=cor_fg_info,
        )
        y += 100
        score_max = 0
    else:
        score_max = max(a["score"] for a in achados_risco)
        nivel, _, _ = classificar_risco(score_max, config)

        # Cor de fundo do bloco varia por risco
        cor_bg = {
            "alto":  (0.99, 0.90, 0.90),
            "medio": (0.99, 0.95, 0.85),
            "baixo": (0.92, 0.96, 0.92),
        }[nivel]
        cor_fg = {
            "alto":  (0.7, 0.1, 0.1),
            "medio": (0.6, 0.4, 0.0),
            "baixo": (0.0, 0.4, 0.1),
        }[nivel]
        nivel_label = {
            "alto": "RISCO ALTO",
            "medio": "RISCO MÉDIO",
            "baixo": "RISCO BAIXO",
        }[nivel]

        page.draw_rect(
            fitz.Rect(MARGEM_LATERAL, y, A4_W - MARGEM_LATERAL, y + 80),
            color=cor_bg, fill=cor_bg,
        )
        page.insert_text(
            (MARGEM_LATERAL + 15, y + 25),
            "RESULTADO DA ANÁLISE",
            fontsize=10, color=cor_fg, fontname="hebo",
        )
        page.insert_text(
            (MARGEM_LATERAL + 15, y + 50),
            nivel_label,
            fontsize=16, color=cor_fg, fontname="hebo",
        )

        plural = "trecho suspeito" if len(achados_risco) == 1 else "trechos suspeitos"
        complemento = ""
        if achados_info:
            n = len(achados_info)
            complemento = f" + {n} alerta informativo" + ("s" if n > 1 else "")
        page.insert_text(
            (MARGEM_LATERAL + 15, y + 68),
            f"{len(achados_risco)} {plural} identificados — pontuação máxima: {score_max}{complemento}",
            fontsize=10, color=cor_fg,
        )
        y += 100

        # Métricas em três colunas (contam apenas achados de risco).
        # Achados estruturais não têm página (origem != None) — ficam fora
        # da contagem de páginas.
        paginas_afetadas = {a["pagina"] for a in achados_risco
                            if a.get("origem") is None}
        col_w = (A4_W - 2 * MARGEM_LATERAL - 20) / 3
        for i, (titulo, valor) in enumerate([
            ("Trechos suspeitos", str(len(achados_risco))),
            ("Páginas com alertas", str(len(paginas_afetadas))),
            ("Maior pontuação", str(score_max)),
        ]):
            x_col = MARGEM_LATERAL + i * (col_w + 10)
            page.draw_rect(
                fitz.Rect(x_col, y, x_col + col_w, y + 50),
                color=CINZA_FUNDO, fill=CINZA_FUNDO,
            )
            page.insert_text(
                (x_col + 10, y + 18),
                titulo,
                fontsize=8, color=CINZA_TEXTO,
            )
            page.insert_text(
                (x_col + 10, y + 40),
                valor,
                fontsize=18, color=AZUL_TJ, fontname="hebo",
            )
        y += 70

    # Aviso institucional (sempre presente)
    y += 10
    page.draw_rect(
        fitz.Rect(MARGEM_LATERAL, y, A4_W - MARGEM_LATERAL, y + 60),
        color=(1, 0.97, 0.88), fill=(1, 0.97, 0.88),
    )
    page.insert_text(
        (MARGEM_LATERAL + 15, y + 18),
        "Aviso institucional",
        fontsize=9, color=(0.6, 0.4, 0), fontname="hebo",
    )
    aviso = (
        "O VejAI aponta indícios, não veredictos. Um alerta alto não "
        "comprova má-fé — pode ser uma marca técnica deixada pelo "
        "processo de digitalização ou outro evento legítimo. A análise "
        "final é sempre humana."
    )
    y_aviso = y + 32
    for linha in _quebrar_texto(aviso, largura_max_chars=85):
        page.insert_text(
            (MARGEM_LATERAL + 15, y_aviso),
            linha, fontsize=8, color=(0.3, 0.2, 0.0),
        )
        y_aviso += 11

    # =========================================================================
    # PÁGINAS DE DETALHAMENTO
    # =========================================================================
    if achados:
        # Agrupa por página do PDF analisado — só achados de CORPO.
        # Estruturais (origem != None) não têm página e vão numa seção própria.
        from collections import defaultdict
        por_pagina = defaultdict(list)
        for a in achados:
            if a.get("origem") is None:
                por_pagina[a["pagina"]].append(a)

        # Ordena por risco decrescente (mesma lógica da UI)
        paginas_ordenadas = sorted(
            por_pagina.keys(),
            key=lambda p: (-max(f["score"] for f in por_pagina[p]), p),
        )

        for pag_pdf in paginas_ordenadas:
            findings = por_pagina[pag_pdf]
            page = doc.new_page(width=A4_W, height=A4_H)
            _desenhar_cabecalho(page)
            y = 90

            # Cabeçalho da seção da página
            score_pagina = max(f["score"] for f in findings)
            nivel_p, _, _ = classificar_risco(score_pagina, config)
            cor_fg_p = {
                "alto":  (0.7, 0.1, 0.1),
                "medio": (0.6, 0.4, 0.0),
                "baixo": (0.0, 0.4, 0.1),
            }[nivel_p]
            nivel_pl = {"alto": "alto", "medio": "médio", "baixo": "baixo"}[nivel_p]

            page.insert_text(
                (MARGEM_LATERAL, y),
                f"Página {pag_pdf} do documento analisado",
                fontsize=14, color=(0, 0, 0), fontname="hebo",
            )
            y += 18
            page.insert_text(
                (MARGEM_LATERAL, y),
                f"Risco {nivel_pl} · pontuação máxima {score_pagina} · "
                f"{len(findings)} {'trecho' if len(findings)==1 else 'trechos'}",
                fontsize=9, color=cor_fg_p,
            )
            y += 25

            # Cada trecho suspeito
            for idx, f in enumerate(findings, 1):
                if y > A4_H - 180:
                    # Quebra de página dentro do mesmo grupo. O rodapé NÃO é
                    # desenhado aqui: a numeração final só é conhecida no fim,
                    # então é aplicada de uma vez no passo de paginação.
                    page = doc.new_page(width=A4_W, height=A4_H)
                    _desenhar_cabecalho(page)
                    y = 90
                    page.insert_text(
                        (MARGEM_LATERAL, y),
                        f"Página {pag_pdf} (continuação)",
                        fontsize=11, color=CINZA_TEXTO, fontname="hebo",
                    )
                    y += 25

                _, _, cor_f = classificar_risco(f["score"], config)
                cor_f_rgb = (
                    int(cor_f[1:3], 16) / 255,
                    int(cor_f[3:5], 16) / 255,
                    int(cor_f[5:7], 16) / 255,
                )

                # Cabeçalho do trecho
                page.draw_rect(
                    fitz.Rect(MARGEM_LATERAL, y, A4_W - MARGEM_LATERAL, y + 22),
                    color=CINZA_FUNDO, fill=CINZA_FUNDO,
                )
                # Guarda defensiva: achados estruturais não têm fonte
                # (não deveriam chegar aqui, mas nunca formatar None).
                fonte_str = (
                    f"   ·   fonte {f['fonte']:.2f}pt"
                    if f.get("fonte") is not None else ""
                )
                page.insert_text(
                    (MARGEM_LATERAL + 8, y + 15),
                    f"Trecho #{idx}   ·   pontuação {f['score']}{fonte_str}",
                    fontsize=9, color=(0.1, 0.1, 0.1), fontname="hebo",
                )
                # Bolinha colorida de risco
                page.draw_circle(
                    fitz.Point(A4_W - MARGEM_LATERAL - 12, y + 11),
                    4,
                    color=cor_f_rgb, fill=cor_f_rgb,
                )
                y += 30

                # Motivos
                page.insert_text(
                    (MARGEM_LATERAL, y),
                    "Motivos:",
                    fontsize=8, color=CINZA_TEXTO, fontname="hebo",
                )
                y += 12
                for motivo in f.get("motivos", []):
                    page.insert_text(
                        (MARGEM_LATERAL + 10, y),
                        f"• {motivo}",
                        fontsize=8, color=(0.1, 0.1, 0.1),
                    )
                    y += 11
                y += 5

                # Conteúdo extraído
                page.insert_text(
                    (MARGEM_LATERAL, y),
                    "Conteúdo identificado:",
                    fontsize=8, color=CINZA_TEXTO, fontname="hebo",
                )
                y += 12

                texto_lim = _texto_seguro(f["texto"])
                # Caixa ao redor do conteúdo
                linhas_texto = _quebrar_texto(texto_lim, largura_max_chars=90)
                altura_caixa = 8 + len(linhas_texto) * 11 + 8
                page.draw_rect(
                    fitz.Rect(MARGEM_LATERAL, y, A4_W - MARGEM_LATERAL, y + altura_caixa),
                    color=(0.98, 0.98, 0.99), fill=(0.98, 0.98, 0.99),
                )
                page.draw_line(
                    fitz.Point(MARGEM_LATERAL, y),
                    fitz.Point(MARGEM_LATERAL, y + altura_caixa),
                    color=cor_f_rgb, width=2,
                )
                y_t = y + 12
                for linha in linhas_texto:
                    page.insert_text(
                        (MARGEM_LATERAL + 10, y_t),
                        linha,
                        fontsize=8, color=(0.1, 0.1, 0.1),
                    )
                    y_t += 11
                y += altura_caixa + 18

    # =========================================================================
    # SEÇÃO DE ESTRUTURA INTERNA (achados sem página: metadados, anotações,
    # formulários, anexos). Renderizada por `origem`, sem fonte/bbox.
    # =========================================================================
    achados_estrutura = [a for a in achados if a.get("origem") is not None]
    if achados_estrutura:
        page = doc.new_page(width=A4_W, height=A4_H)
        _desenhar_cabecalho(page)
        y = 90
        page.insert_text(
            (MARGEM_LATERAL, y),
            "Estrutura interna do documento",
            fontsize=14, color=(0, 0, 0), fontname="hebo",
        )
        y += 18
        for linha in _quebrar_texto(
            "Texto encontrado fora do corpo (metadados, anotações, "
            "formulários ou anexos) — não é exibido ao leitor que abre o "
            "documento, mas é lido por sistemas de IA que o processam.",
            largura_max_chars=95,
        ):
            page.insert_text((MARGEM_LATERAL, y), linha,
                             fontsize=9, color=CINZA_TEXTO)
            y += 12
        y += 12

        for idx, f in enumerate(achados_estrutura, 1):
            if y > A4_H - 170:
                # rodapé aplicado de uma vez no passo final de paginação
                page = doc.new_page(width=A4_W, height=A4_H)
                _desenhar_cabecalho(page)
                y = 90

            _, _, cor_f = classificar_risco(f["score"], config)
            cor_f_rgb = (
                int(cor_f[1:3], 16) / 255,
                int(cor_f[3:5], 16) / 255,
                int(cor_f[5:7], 16) / 255,
            )

            page.draw_rect(
                fitz.Rect(MARGEM_LATERAL, y, A4_W - MARGEM_LATERAL, y + 22),
                color=CINZA_FUNDO, fill=CINZA_FUNDO,
            )
            page.insert_text(
                (MARGEM_LATERAL + 8, y + 15),
                f"Origem: {f.get('origem', '?')}   ·   pontuação {f['score']}",
                fontsize=9, color=(0.1, 0.1, 0.1), fontname="hebo",
            )
            page.draw_circle(
                fitz.Point(A4_W - MARGEM_LATERAL - 12, y + 11),
                4, color=cor_f_rgb, fill=cor_f_rgb,
            )
            y += 30

            page.insert_text((MARGEM_LATERAL, y), "Motivos:",
                             fontsize=8, color=CINZA_TEXTO, fontname="hebo")
            y += 12
            for motivo in f.get("motivos", []):
                page.insert_text((MARGEM_LATERAL + 10, y), f"• {motivo}",
                                 fontsize=8, color=(0.1, 0.1, 0.1))
                y += 11
            y += 5

            page.insert_text((MARGEM_LATERAL, y), "Conteúdo identificado:",
                             fontsize=8, color=CINZA_TEXTO, fontname="hebo")
            y += 12
            texto_lim = _texto_seguro(f["texto"])
            linhas_texto = _quebrar_texto(texto_lim, largura_max_chars=90)
            altura_caixa = 8 + len(linhas_texto) * 11 + 8
            page.draw_rect(
                fitz.Rect(MARGEM_LATERAL, y, A4_W - MARGEM_LATERAL, y + altura_caixa),
                color=(0.98, 0.98, 0.99), fill=(0.98, 0.98, 0.99),
            )
            page.draw_line(
                fitz.Point(MARGEM_LATERAL, y),
                fitz.Point(MARGEM_LATERAL, y + altura_caixa),
                color=cor_f_rgb, width=2,
            )
            y_t = y + 12
            for linha in linhas_texto:
                page.insert_text((MARGEM_LATERAL + 10, y_t), linha,
                                 fontsize=8, color=(0.1, 0.1, 0.1))
                y_t += 11
            y += altura_caixa + 18

    # =========================================================================
    # Adiciona rodapé/paginação em todas as páginas
    # =========================================================================
    total = doc.page_count
    for i in range(total):
        _desenhar_rodape(doc[i], i + 1, total, gerado_em)

    # Bytes do PDF
    pdf_bytes = doc.tobytes()
    doc.close()

    # Nome sugerido para download
    timestamp = datetime.now().strftime("%Y%m%d-%H%M")
    nome_base = "documento"
    if nome_arquivo:
        from pathlib import Path
        nome_base = Path(nome_arquivo).stem[:40]
    nome_sugerido = f"VejAI-relatorio-{nome_base}-{timestamp}.pdf"

    return pdf_bytes, nome_sugerido
