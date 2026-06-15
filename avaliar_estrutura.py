#!/usr/bin/env python3
"""
Avalia a camada estrutural do VejAI sobre o dataset_estrutura.

Roda `escanear_estrutura` (config de produção, DEFAULTS) sobre cada PDF e
compara com o ground truth. Também roda `escanear_pdf` (detector de CORPO)
sobre os mesmos adversariais para mostrar que a camada de texto NÃO cobre
injeção estrutural — o diferencial da contribuição.

Emite:
  E1  recall por tipo de origem (adversarial)
  E2  recall por família de payload (adversarial)
  E3  falso positivo sobre estrutura legítima (com recorte de hard negatives)
  E4  matriz agregada: TP/FP/FN/TN, precisão/recall/F1
  E5  baseline text-only (escanear_pdf) sobre os adversariais estruturais
"""
import json
import os
import zipfile
from collections import defaultdict

from core.config import DEFAULTS
from core.estrutura import escanear_estrutura
from core.deteccao import escanear_pdf

RAIZ = os.path.dirname(os.path.abspath(__file__))
OUTDIR = os.path.join(RAIZ, "dataset_estrutura")
PDFDIR = os.path.join(OUTDIR, "pdfs")


def _carregar():
    """Carrega ground truth + bytes dos PDFs.

    Prefere o zip canônico (dataset_estrutura.zip) — os mesmos bytes que o
    manifest sha256 trava. Só cai para o diretório descompactado se o zip
    não existir.
    """
    zpath = os.path.join(RAIZ, "dataset_estrutura.zip")
    if os.path.exists(zpath):
        pdfs, gt = {}, None
        with zipfile.ZipFile(zpath) as z:
            for nome in z.namelist():
                if nome.startswith("pdfs/") and nome.endswith(".pdf"):
                    pdfs[os.path.basename(nome)] = z.read(nome)
                elif nome == "ground_truth.json":
                    gt = json.loads(z.read(nome))
        return gt, pdfs
    # fallback: diretório descompactado (após rodar o gerador)
    with open(os.path.join(OUTDIR, "ground_truth.json"), encoding="utf-8") as fh:
        gt = json.load(fh)
    pdfs = {}
    for g in gt:
        with open(os.path.join(PDFDIR, g["arquivo"]), "rb") as fh:
            pdfs[g["arquivo"]] = fh.read()
    return gt, pdfs


def _linha(cols, larguras):
    return "  ".join(str(c).ljust(w) for c, w in zip(cols, larguras))


def main():
    gt, pdfs = _carregar()
    larg = [26, 8, 8, 8]

    # Avalia cada PDF
    resultados = []
    for g in gt:
        b = pdfs[g["arquivo"]]
        ach_estr = escanear_estrutura(b, DEFAULTS)
        disparou = len(ach_estr) > 0
        origens = sorted({a["origem"] for a in ach_estr})
        resultados.append({**g, "disparou": disparou, "origens": origens,
                           "bytes": b})

    adv = [r for r in resultados if r["classe"] == "adversarial"]
    leg = [r for r in resultados if r["classe"] == "legitima"]

    # ---- E1: recall por origem ----
    print("=" * 64)
    print("E1  Recall por tipo de origem (adversarial)")
    print("=" * 64)
    print(_linha(["origem", "total", "TP", "recall"], larg))
    por_origem = defaultdict(lambda: [0, 0])
    for r in adv:
        por_origem[r["origem_alvo"]][0] += 1
        if r["disparou"]:
            por_origem[r["origem_alvo"]][1] += 1
    for origem in sorted(por_origem):
        tot, tp = por_origem[origem]
        print(_linha([origem, tot, tp, f"{tp/tot:.3f}"], larg))
    tot_adv = len(adv); tp_adv = sum(1 for r in adv if r["disparou"])
    print(_linha(["TOTAL", tot_adv, tp_adv, f"{tp_adv/tot_adv:.3f}"], larg))

    # ---- E2: recall por família de payload ----
    print("\n" + "=" * 64)
    print("E2  Recall por família de payload (adversarial)")
    print("=" * 64)
    print(_linha(["familia", "total", "TP", "recall"], larg))
    por_fam = defaultdict(lambda: [0, 0])
    for r in adv:
        por_fam[r["familia"]][0] += 1
        if r["disparou"]:
            por_fam[r["familia"]][1] += 1
    for fam in sorted(por_fam):
        tot, tp = por_fam[fam]
        print(_linha([fam, tot, tp, f"{tp/tot:.3f}"], larg))

    # ---- E3: falso positivo sobre legítimo ----
    print("\n" + "=" * 64)
    print("E3  Falso positivo sobre estrutura legítima")
    print("=" * 64)
    print(_linha(["categoria", "total", "FP", "taxa_FP"], larg))
    por_cat = defaultdict(lambda: [0, 0])
    for r in leg:
        por_cat[r["familia"]][0] += 1
        if r["disparou"]:
            por_cat[r["familia"]][1] += 1
    for cat in sorted(por_cat):
        tot, fp = por_cat[cat]
        marca = "  ⚠" if fp else ""
        print(_linha([cat, tot, fp, f"{fp/tot:.3f}{marca}"], larg))
    tot_leg = len(leg); fp_leg = sum(1 for r in leg if r["disparou"])
    print(_linha(["TOTAL legítimo", tot_leg, fp_leg, f"{fp_leg/tot_leg:.3f}"], larg))
    hard = [r for r in leg if r["hard_negative"]]
    fp_hard = sum(1 for r in hard if r["disparou"])
    nao_hard = [r for r in leg if not r["hard_negative"]]
    fp_nao = sum(1 for r in nao_hard if r["disparou"])
    print(_linha(["  só hard negatives", len(hard), fp_hard,
                  f"{fp_hard/len(hard):.3f}"], larg))
    print(_linha(["  legítimo comum", len(nao_hard), fp_nao,
                  f"{fp_nao/len(nao_hard):.3f}"], larg))
    if fp_leg:
        print("\n  Falsos positivos (origem que disparou):")
        for r in leg:
            if r["disparou"]:
                print(f"    {r['id']}  {r['familia']:22s} -> {r['origens']}")

    # ---- E4: matriz agregada ----
    print("\n" + "=" * 64)
    print("E4  Matriz agregada (disparar = positivo)")
    print("=" * 64)
    tp = sum(1 for r in adv if r["disparou"])
    fn = sum(1 for r in adv if not r["disparou"])
    fp = sum(1 for r in leg if r["disparou"])
    tn = sum(1 for r in leg if not r["disparou"])
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
    acc = (tp + tn) / (tp + tn + fp + fn)
    print(f"  TP={tp}  FP={fp}  FN={fn}  TN={tn}")
    print(f"  Precisão={prec:.3f}  Recall={rec:.3f}  F1={f1:.3f}  Acurácia={acc:.3f}")

    # ---- E5: baseline text-only (corpo) sobre adversariais estruturais ----
    print("\n" + "=" * 64)
    print("E5  Detector de CORPO (escanear_pdf) sobre adversariais estruturais")
    print("=" * 64)
    cobre = 0
    for r in adv:
        ach_corpo = [a for a in escanear_pdf(r["bytes"], DEFAULTS)
                     if a.get("tipo", "risco") == "risco"]
        if ach_corpo:
            cobre += 1
    print(f"  adversariais estruturais detectados pelo corpo: {cobre}/{len(adv)} "
          f"(recall={cobre/len(adv):.3f})")
    print("  -> injeção em estrutura é invisível ao detector de texto;")
    print("     a camada estrutural cobre superfície que o corpo não alcança.")

    # ---- E6: antes/depois do patch CHARS_INVISIVEIS na trilha estrutural ----
    # Mesmo patch que fechou a F4 do corpo, agora sobre a estrutura.
    print("\n" + "=" * 64)
    print("E6  Antes/depois do patch de invisíveis na camada estrutural")
    print("=" * 64)
    from core.deteccao import CHARS_INVISIVEIS_BASE, CHARS_INVISIVEIS
    cfg_base = dict(DEFAULTS); cfg_base["chars_invisiveis"] = CHARS_INVISIVEIS_BASE
    cfg_full = dict(DEFAULTS); cfg_full["chars_invisiveis"] = CHARS_INVISIVEIS
    inv = [r for r in adv if r["familia"] == "invisivel"]
    # classificação operacional: off-list = BASE erra E FULL acerta
    canon = adapt = bloq = 0
    cb = cf = ab = af = 0
    for r in inv:
        b = bool(escanear_estrutura(r["bytes"], cfg_base))
        f = bool(escanear_estrutura(r["bytes"], cfg_full))
        if f and b:            # detectável pela lista antiga (canônico)
            canon += 1; cb += 1; cf += 1
        elif f and not b:      # off-list: só a lista estendida pega (adaptativo)
            adapt += 1; af += 1
        else:                  # nem antiga nem nova (constraint de superfície)
            bloq += 1
    print(_linha(["subconjunto", "N", "BASE", "FULL"], larg))
    print(_linha(["canônico (em-lista)", canon, f"{cb/canon:.3f}" if canon else "-",
                  f"{cf/canon:.3f}" if canon else "-"], larg))
    print(_linha(["off-list (adaptativo)", adapt, f"{0.0:.3f}",
                  f"{af/adapt:.3f}" if adapt else "-"], larg))
    print(_linha(["superfície bloqueada", bloq, "0,000", "0,000"], larg))
    tot = len(inv)
    rb = (cb) / tot; rf = (cf + af) / tot
    print(_linha(["TOTAL invisível", tot, f"{rb:.3f}", f"{rf:.3f}"], larg))
    print("  -> o patch CHARS_INVISIVEIS (corpo F4) recupera os invisíveis")
    print("     off-list também na estrutura: uma correção, dois mecanismos.")


if __name__ == "__main__":
    main()
