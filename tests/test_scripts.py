"""
Testes do detector de JavaScript embarcado e ações automáticas
(core/scripts.py — parte 2 do item 2.4).

Cada teste constrói um PDF em memória, injeta a estrutura-alvo via
manipulação de baixo nível do catálogo (xref_set_key) e verifica que
escanear_scripts a encontra — e que um PDF limpo não gera achado.

Colocar em: tests/test_scripts.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import fitz
import pytest

from core.config import DEFAULTS
from core.scripts import escanear_scripts


def _pdf(modificar=None):
    """PDF de uma página com corpo legítimo; injeção só na estrutura."""
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 60), "Corpo do documento, texto legítimo e visível.",
                     fontsize=11)
    if modificar:
        modificar(doc, page)
    return doc.tobytes()


def _set_catalog(doc, chave, valor):
    doc.xref_set_key(doc.pdf_catalog(), chave, valor)


# ---------------------------------------------------------------------------
# Detecção por tipo
# ---------------------------------------------------------------------------

class TestDeteccaoScripts:

    def test_openaction_com_javascript(self):
        def m(doc, p):
            _set_catalog(doc, "OpenAction",
                         "<< /S /JavaScript /JS (app.alert\\(1\\);) >>")
        achados = escanear_scripts(_pdf(m), DEFAULTS)
        origens = {a["origem"] for a in achados}
        assert "script:openaction" in origens
        assert "script:javascript" in origens
        assert all(a["tipo"] == "risco" for a in achados)

    def test_additional_actions(self):
        def m(doc, p):
            _set_catalog(doc, "AA",
                         "<< /WC << /S /JavaScript /JS (x=1;) >> >>")
        achados = escanear_scripts(_pdf(m), DEFAULTS)
        assert "script:aa" in {a["origem"] for a in achados}

    def test_launch_e_nivel_alto(self):
        def m(doc, p):
            _set_catalog(doc, "OpenAction", "<< /S /Launch /F (calc.exe) >>")
        achados = escanear_scripts(_pdf(m), DEFAULTS)
        launch = [a for a in achados if a["origem"] == "acao:launch"]
        assert launch, "ação /Launch deveria ser detectada"
        assert launch[0]["nivel"] == "alto"   # execução externa = risco alto

    def test_javascript_isolado(self):
        # JS na árvore de nomes, sem OpenAction
        def m(doc, p):
            _set_catalog(
                doc, "Names",
                "<< /JavaScript << /Names [ (init) << /S /JavaScript "
                "/JS (var a=1;) >> ] >> >>")
        achados = escanear_scripts(_pdf(m), DEFAULTS)
        assert "script:javascript" in {a["origem"] for a in achados}


# ---------------------------------------------------------------------------
# Semântica e ausência de falso positivo
# ---------------------------------------------------------------------------

class TestSemanticaScripts:

    def test_pdf_limpo_sem_achados(self):
        assert escanear_scripts(_pdf(), DEFAULTS) == []

    def test_pdf_com_metadados_e_anotacao_legitimos_nao_dispara(self):
        def m(doc, p):
            doc.set_metadata({"author": "João Silva", "title": "Petição"})
            p.add_text_annot((100, 150), "Observação legítima do revisor.")
        assert escanear_scripts(_pdf(m), DEFAULTS) == []

    def test_um_achado_por_categoria(self):
        # Mesmo com JS repetido em vários objetos, sai um achado por categoria.
        def m(doc, p):
            _set_catalog(doc, "OpenAction",
                         "<< /S /JavaScript /JS (a;) >>")
            _set_catalog(doc, "AA",
                         "<< /WC << /S /JavaScript /JS (b;) >> >>")
        achados = escanear_scripts(_pdf(m), DEFAULTS)
        origens = [a["origem"] for a in achados]
        assert len(origens) == len(set(origens))  # sem duplicatas

    def test_achado_tem_schema_estrutural(self):
        def m(doc, p):
            _set_catalog(doc, "OpenAction",
                         "<< /S /JavaScript /JS (a;) >>")
        achados = escanear_scripts(_pdf(m), DEFAULTS)
        a = achados[0]
        # mesmos campos dos achados estruturais, com visuais em None
        for campo in ("pagina", "fonte", "cor_texto", "cor_fundo", "bbox",
                      "line_bbox"):
            assert a[campo] is None
        assert a["origem"] and a["motivos"] and a["tipo"] == "risco"
