"""Testes da geração do relatório PDF (core/relatorio.py)."""
import fitz
import pytest

from core.config import DEFAULTS
from core.deteccao import escanear_pdf
from core.relatorio import gerar_relatorio_pdf


def _gerar(achados, **kwargs):
    """Helper: chama gerar_relatorio_pdf com defaults razoáveis."""
    defaults = dict(
        achados=achados,
        config=DEFAULTS,
        pdf_hash="abc123",
        nome_arquivo="teste.pdf",
        num_paginas_pdf=5,
        usuario_nome="Maria Silva",
        usuario_email="maria@tjsp.jus.br",
    )
    defaults.update(kwargs)
    return gerar_relatorio_pdf(**defaults)


class TestRelatorio:
    def test_relatorio_sem_achados_apenas_capa(self):
        """Documento limpo → relatório só tem capa, sem detalhamento."""
        bytes_pdf, nome = _gerar(achados=[])
        assert isinstance(bytes_pdf, bytes)
        assert len(bytes_pdf) > 0

        doc = fitz.open(stream=bytes_pdf, filetype="pdf")
        assert doc.page_count == 1
        # Capa menciona "Nenhum indício suspeito identificado"
        texto_capa = doc[0].get_text()
        assert "Nenhum" in texto_capa or "nenhum" in texto_capa
        doc.close()

    def test_relatorio_com_achados_inclui_detalhamento(
        self, pdf_branco_no_branco
    ):
        """Documento com achados → relatório tem capa + páginas de detalhe."""
        achados = escanear_pdf(pdf_branco_no_branco, DEFAULTS)
        assert len(achados) > 0  # sanity check

        bytes_pdf, _ = _gerar(achados=achados)
        doc = fitz.open(stream=bytes_pdf, filetype="pdf")
        assert doc.page_count >= 2  # capa + ao menos uma página de detalhamento
        doc.close()

    def test_nome_sugerido_inclui_timestamp(self):
        _, nome = _gerar(achados=[])
        assert nome.startswith("VejAI-relatorio-")
        assert nome.endswith(".pdf")

    def test_nome_sugerido_inclui_nome_arquivo(self):
        _, nome = _gerar(achados=[], nome_arquivo="peticao_inicial.pdf")
        assert "peticao_inicial" in nome

    def test_capa_contem_metadados(self, pdf_branco_no_branco):
        achados = escanear_pdf(pdf_branco_no_branco, DEFAULTS)
        bytes_pdf, _ = _gerar(
            achados=achados,
            pdf_hash="hash-de-teste-único",
            nome_arquivo="processo_xyz.pdf",
            usuario_nome="João Silva",
            usuario_email="joao@tjsp.jus.br",
        )
        doc = fitz.open(stream=bytes_pdf, filetype="pdf")
        texto = doc[0].get_text()
        assert "hash-de-teste-único" in texto
        assert "processo_xyz.pdf" in texto
        assert "João Silva" in texto
        assert "joao@tjsp.jus.br" in texto
        doc.close()

    def test_capa_classifica_risco_alto(self, pdf_branco_no_branco):
        """Achados com score alto → capa marca RISCO ALTO."""
        achados = escanear_pdf(pdf_branco_no_branco, DEFAULTS)
        # Garante que o caso é mesmo de risco alto
        assert max(a["score"] for a in achados) >= DEFAULTS["limiar_risco_alto"]

        bytes_pdf, _ = _gerar(achados=achados)
        doc = fitz.open(stream=bytes_pdf, filetype="pdf")
        texto_capa = doc[0].get_text()
        assert "ALTO" in texto_capa
        doc.close()

    def test_relatorio_inclui_aviso_institucional(self, pdf_branco_no_branco):
        """Frase 'indícios, não veredictos' deve estar sempre presente."""
        achados = escanear_pdf(pdf_branco_no_branco, DEFAULTS)
        bytes_pdf, _ = _gerar(achados=achados)
        doc = fitz.open(stream=bytes_pdf, filetype="pdf")
        texto = doc[0].get_text()
        assert "indícios" in texto
        assert "veredictos" in texto
        doc.close()

    def test_relatorio_pdf_e_valido(self, pdf_branco_no_branco):
        """Os bytes gerados devem abrir como PDF sem erro."""
        achados = escanear_pdf(pdf_branco_no_branco, DEFAULTS)
        bytes_pdf, _ = _gerar(achados=achados)
        # Se não for PDF válido, fitz.open levanta exceção
        doc = fitz.open(stream=bytes_pdf, filetype="pdf")
        assert doc.page_count > 0
        doc.close()
