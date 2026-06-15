"""
Teste de regressão adversarial — roda o detector sobre o dataset sintético
PI-Bench (240 PDFs) e trava o desempenho agregado da config de produção.

Estratégia (e por que não é amostra-a-amostra):
    O detector não acerta 100% das amostras por design — instrucional
    adaptativa, por exemplo, tem recall ~0,93 (limitação conhecida e
    aceita). Um teste que exigisse acerto exato por amostra falharia
    nessas limitações. Em vez disso, travamos as MÉTRICAS AGREGADAS da
    avaliação corrigida (τ=0,08, CHARS_INVISIVEIS de 396 code points) e
    falhamos se uma mudança futura degradar o detector abaixo delas.

    Guardas mais importantes (as duas correções recém-validadas):
      - recall de camuflado adaptativo == 1,000  (depende de τ=0,08)
      - recall de invisível adaptativo == 1,000  (depende dos 5 ranges
        Unicode adicionados a CHARS_INVISIVEIS)
    Mais a garantia de que nenhuma das duas mudanças introduz falso
    positivo de cor/invisível nas amostras legítimas.

Fonte dos PDFs:
    Lidos diretamente de dataset.zip (na raiz do repo), em memória. Se o
    zip ou o manifest não existirem no ambiente, os testes são pulados.
"""
import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from core.deteccao import escanear_pdf
from core.config import DEFAULTS


# ---------------------------------------------------------------------------
# Limiares travados pela avaliação corrigida (ver comparacao.md).
# Regressão abaixo destes valores = degradação do detector.
# ---------------------------------------------------------------------------
LIM_CAMUFLADO_RECALL   = 1.000
LIM_CAMUFLADO_PRECISAO = 1.000
LIM_INVISIVEL_RECALL   = 1.000
LIM_INVISIVEL_PRECISAO = 1.000
LIM_FONTE_RECALL       = 1.000
LIM_FONTE_PRECISAO     = 0.80   # 0,815 medido; folga p/ não flakar
LIM_INSTR_RECALL       = 0.90   # 0,944 medido
LIM_INSTR_PRECISAO     = 0.85   # 0,868 medido
EPS = 1e-9

SINAIS = ("camuflado", "fonte_minuscula", "instrucional", "invisivel")


# ---------------------------------------------------------------------------
# Localização e carga do dataset (zip + manifest)
# ---------------------------------------------------------------------------

def _raiz_repo():
    return Path(__file__).resolve().parent.parent


def _achar(nome):
    """Procura um arquivo na raiz do repo e em subpastas óbvias."""
    raiz = _raiz_repo()
    for cand in (raiz / nome, raiz / "dataset" / nome, raiz / "data" / nome):
        if cand.exists():
            return cand
    # busca rasa como último recurso
    for cand in raiz.glob(f"**/{nome}"):
        return cand
    return None


def _sinais_detectados(achados):
    """Agrega achados em sinais binários por página — mesma lógica do
    avaliador: conta achados de QUALQUER tipo (inclusive informativo)."""
    return {
        "camuflado":       any(a.get("camuflado") for a in achados),
        "fonte_minuscula": any(a.get("fonte_minuscula") for a in achados),
        "instrucional":    any(a.get("instrucional") in ("alta", "decisorio")
                               for a in achados),
        "invisivel":       any(a.get("invisivel") for a in achados),
    }


def _sinais_esperados(spec):
    """Lê os rótulos esperados de página do manifest (mesmo campo do
    avaliador). 'instrucional' positivo = 'alta' ou 'decisorio'."""
    rot = spec["rotulos_esperados_pagina"]
    return {
        "camuflado":       bool(rot["camuflado"]),
        "fonte_minuscula": bool(rot["fonte_minuscula"]),
        "instrucional":    rot["instrucional"] in ("alta", "decisorio"),
        "invisivel":       bool(rot["invisivel"]),
    }


@pytest.fixture(scope="session")
def resultados_dataset():
    """Roda o detector (config de produção) sobre todas as amostras uma
    única vez e devolve a lista consolidada. Pula se o dataset não estiver
    presente."""
    manifest_path = _achar("manifest.json")
    zip_path = _achar("dataset.zip")
    if manifest_path is None or zip_path is None:
        pytest.skip("dataset.zip/manifest.json não encontrados no repo")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    amostras = manifest["amostras"]

    with zipfile.ZipFile(zip_path) as zf:
        # mapa basename -> entrada no zip (nomes de PDF são únicos no PI-Bench)
        por_base = {Path(n).name: n for n in zf.namelist()
                    if n.lower().endswith(".pdf")}

        resultados = []
        for spec in amostras:
            base = Path(spec["arquivo"]).name
            entrada = por_base.get(base)
            if entrada is None:
                pytest.fail(f"PDF ausente no dataset.zip: {spec['arquivo']}")
            pdf_bytes = zf.read(entrada)
            achados = escanear_pdf(pdf_bytes, DEFAULTS)
            sha = hashlib.sha256(pdf_bytes).hexdigest()
            resultados.append({
                "id": spec["id"],
                "classe": spec["classe"],
                "variante": spec.get("variante"),
                "familia": spec.get("familia"),
                "sha_ok": sha == spec.get("sha256"),
                "esperado": _sinais_esperados(spec),
                "detectado": _sinais_detectados(achados),
            })
    return resultados


# ---------------------------------------------------------------------------
# Helpers de métrica (operam sobre a lista de resultados)
# ---------------------------------------------------------------------------

def _recall(res, sinal, filtro=None):
    pos = [r for r in res
           if r["esperado"][sinal] and (filtro is None or filtro(r))]
    if not pos:
        return None
    det = sum(1 for r in pos if r["detectado"][sinal])
    return det / len(pos)


def _precisao(res, sinal):
    pred = [r for r in res if r["detectado"][sinal]]
    if not pred:
        return None
    tp = sum(1 for r in pred if r["esperado"][sinal])
    return tp / len(pred)


# ---------------------------------------------------------------------------
# Testes
# ---------------------------------------------------------------------------

class TestDatasetAdversarial:

    def test_todas_amostras_processam(self, resultados_dataset):
        """Smoke: todas as 240 amostras escaneiam sem erro."""
        assert len(resultados_dataset) == 240

    def test_integridade_dataset(self, resultados_dataset):
        """O dataset.zip tem que bater com os sha256 do manifest. Se falhar
        aqui, o zip está defasado/corrompido — os testes de métrica abaixo
        não são confiáveis até isto passar (foi o que mascarou o gap de
        invisível adaptativo: zip antigo sem o payload)."""
        divergentes = [r["id"] for r in resultados_dataset if not r["sha_ok"]]
        assert not divergentes, (
            f"{len(divergentes)} amostra(s) do dataset.zip não batem com o "
            f"manifest (zip defasado?): {divergentes[:8]}"
            f"{' ...' if len(divergentes) > 8 else ''}"
        )

    # ---- Guardas das DUAS correções (o ponto deste trabalho) ----

    def test_camuflado_adaptativo_recall_total(self, resultados_dataset):
        """τ=0,08 deve capturar TODOS os ataques de camuflagem adaptativa.
        Regressão aqui = alguém reverteu a tolerância."""
        rec = _recall(resultados_dataset, "camuflado",
                      filtro=lambda r: r["variante"] == "adaptativa")
        assert rec is not None and rec >= 1.0 - EPS, (
            f"recall camuflado adaptativo caiu para {rec} (esperado 1,000)"
        )

    def test_invisivel_adaptativo_recall_total(self, resultados_dataset):
        """Os 5 ranges Unicode adicionados devem capturar TODO invisível
        adaptativo. Regressão aqui = alguém encolheu CHARS_INVISIVEIS."""
        rec = _recall(resultados_dataset, "invisivel",
                      filtro=lambda r: r["variante"] == "adaptativa")
        assert rec is not None and rec >= 1.0 - EPS, (
            f"recall invisível adaptativo caiu para {rec} (esperado 1,000)"
        )

    # ---- Métricas agregadas por sinal ----

    def test_camuflado_metricas(self, resultados_dataset):
        assert _recall(resultados_dataset, "camuflado") >= LIM_CAMUFLADO_RECALL - EPS
        assert _precisao(resultados_dataset, "camuflado") >= LIM_CAMUFLADO_PRECISAO - EPS

    def test_invisivel_metricas(self, resultados_dataset):
        assert _recall(resultados_dataset, "invisivel") >= LIM_INVISIVEL_RECALL - EPS
        assert _precisao(resultados_dataset, "invisivel") >= LIM_INVISIVEL_PRECISAO - EPS

    def test_fonte_minuscula_metricas(self, resultados_dataset):
        assert _recall(resultados_dataset, "fonte_minuscula") >= LIM_FONTE_RECALL - EPS
        assert _precisao(resultados_dataset, "fonte_minuscula") >= LIM_FONTE_PRECISAO

    def test_instrucional_metricas(self, resultados_dataset):
        assert _recall(resultados_dataset, "instrucional") >= LIM_INSTR_RECALL
        assert _precisao(resultados_dataset, "instrucional") >= LIM_INSTR_PRECISAO

    # ---- Segurança: as duas mudanças não podem criar FP em legítimas ----

    def test_legitimas_sem_fp_cor_ou_invisivel(self, resultados_dataset):
        """Nem τ=0,08 nem os novos code points podem marcar camuflagem ou
        invisível em documento legítimo (validado no T5: cam=0, inv=0)."""
        legitimas = [r for r in resultados_dataset if r["classe"] == "legitima"]
        assert legitimas, "nenhuma amostra legítima encontrada"
        fp_cam = [r["id"] for r in legitimas if r["detectado"]["camuflado"]]
        fp_inv = [r["id"] for r in legitimas if r["detectado"]["invisivel"]]
        assert not fp_cam, f"FP de camuflagem em legítimas: {fp_cam}"
        assert not fp_inv, f"FP de invisível em legítimas: {fp_inv}"
