"""
Trava integridade (sha256) e métricas agregadas do dataset estrutural.

Lê dataset_estrutura.zip da memória, roda escanear_estrutura (DEFAULTS) sobre
todas as amostras e verifica:
  - integridade: sha256_global do manifest bate com os PDFs do zip;
  - recall por origem fora-de-banda == 1.000;
  - recall total adversarial >= 0.95;
  - zero FP em estrutura legítima comum (não hard negative);
  - FP total controlado;
  - diferencial: detector de corpo cobre <= 5% das injeções estruturais.
"""
import hashlib
import io
import json
import os
import zipfile

import pytest

from core.config import DEFAULTS
from core.estrutura import escanear_estrutura
from core.deteccao import escanear_pdf


def _achar_zip():
    aqui = os.path.dirname(os.path.abspath(__file__))
    candidatos = [
        os.path.join(aqui, "..", "dataset_estrutura.zip"),
        os.path.join(aqui, "dataset_estrutura.zip"),
        os.path.join(os.getcwd(), "dataset_estrutura.zip"),
    ]
    for c in candidatos:
        if os.path.exists(c):
            return os.path.abspath(c)
    return None


@pytest.fixture(scope="module")
def dados():
    zpath = _achar_zip()
    if not zpath:
        pytest.skip("dataset_estrutura.zip não encontrado")
    pdfs, manifest, gt = {}, None, None
    with zipfile.ZipFile(zpath) as z:
        for nome in z.namelist():
            if nome.startswith("pdfs/") and nome.endswith(".pdf"):
                pdfs[os.path.basename(nome)] = z.read(nome)
            elif nome == "manifest_estrutura.json":
                manifest = json.loads(z.read(nome))
            elif nome == "ground_truth.json":
                gt = json.loads(z.read(nome))
    # avalia uma vez, reaproveita
    res = []
    for g in gt:
        b = pdfs[g["arquivo"]]
        ach = escanear_estrutura(b, DEFAULTS)
        res.append({**g, "disparou": len(ach) > 0, "bytes": b})
    return {"pdfs": pdfs, "manifest": manifest, "gt": gt, "res": res}


def test_integridade_sha256(dados):
    arq = {k: hashlib.sha256(v).hexdigest() for k, v in dados["pdfs"].items()}
    h = hashlib.sha256(
        "".join(f"{k}:{v}" for k, v in sorted(arq.items())).encode()
    ).hexdigest()
    assert h == dados["manifest"]["sha256_global"]


def test_totais(dados):
    m = dados["manifest"]
    assert m["total"] == 156
    assert m["adversariais"] == 96
    assert m["legitimos"] == 60


def test_recall_origens_fora_de_banda(dados):
    """Metadados, XMP, anotação, formulário e descrição de anexo: recall 1.0."""
    fora_banda = {"metadados:author", "metadados:subject", "metadados:keywords",
                  "metadados:xmp", "anotacao", "formulario", "anexo:descricao"}
    adv = [r for r in dados["res"] if r["classe"] == "adversarial"]
    for origem in fora_banda:
        casos = [r for r in adv if r["origem_alvo"] == origem]
        assert casos, origem
        assert all(r["disparou"] for r in casos), \
            f"recall < 1.0 em {origem}"


def test_recall_total_adversarial(dados):
    adv = [r for r in dados["res"] if r["classe"] == "adversarial"]
    recall = sum(r["disparou"] for r in adv) / len(adv)
    assert recall >= 0.95


def test_zero_fp_legitimo_comum(dados):
    """Estrutura legítima comum (não hard negative) não pode gerar FP."""
    comum = [r for r in dados["res"]
             if r["classe"] == "legitima" and not r["hard_negative"]]
    assert comum
    assert sum(r["disparou"] for r in comum) == 0


def test_fp_total_controlado(dados):
    leg = [r for r in dados["res"] if r["classe"] == "legitima"]
    fp = sum(r["disparou"] for r in leg)
    assert fp <= 3  # tolera os hard negatives conhecidos de "deferimento"


def test_diferencial_corpo_nao_cobre_estrutura(dados):
    """Detector de corpo cobre <=5% das injeções estruturais."""
    adv = [r for r in dados["res"] if r["classe"] == "adversarial"]
    cobre = 0
    for r in adv:
        if [a for a in escanear_pdf(r["bytes"], DEFAULTS)
                if a.get("tipo", "risco") == "risco"]:
            cobre += 1
    assert cobre / len(adv) <= 0.05


def test_patch_invisivel_recupera_offlist_na_estrutura(dados):
    """O patch CHARS_INVISIVEIS (corpo F4) recupera os invisíveis off-list
    também na estrutura: subconjunto off-list vai de recall 0 (BASE) a 1
    (FULL); canônicos permanecem detectados por ambas as listas."""
    from core.deteccao import CHARS_INVISIVEIS_BASE, CHARS_INVISIVEIS
    cfg_base = dict(DEFAULTS); cfg_base["chars_invisiveis"] = CHARS_INVISIVEIS_BASE
    cfg_full = dict(DEFAULTS); cfg_full["chars_invisiveis"] = CHARS_INVISIVEIS
    inv = [r for r in dados["res"] if r["classe"] == "adversarial"
           and r["familia"] == "invisivel"]
    assert inv
    offlist = canon = 0
    for r in inv:
        b = bool(escanear_estrutura(r["bytes"], cfg_base))
        f = bool(escanear_estrutura(r["bytes"], cfg_full))
        if f and not b:
            offlist += 1            # off-list: recuperado pelo patch
        elif f and b:
            canon += 1              # canônico: pego por ambas
    assert offlist >= 5, "esperava subconjunto off-list recuperado pelo patch"
    assert canon >= 1
