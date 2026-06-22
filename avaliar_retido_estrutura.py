#!/usr/bin/env python3
"""
avaliar_retido_estrutura.py — Roda o detector estrutural (config de produção
CONGELADA) sobre o conjunto retido estrutural e reporta recall por família/bloco
e FPR. Avalie UMA única vez.

Reusa core.estrutura.escanear_estrutura (o detector real da camada estrutural) e
o CHARS_INVISIVEIS de produção. "Disparo" = a varredura estrutural devolve ao
menos um achado de risco. Rode a partir da raiz do projeto (~/VejAI).

USO
  python avaliar_retido_estrutura.py \
      --ground-truth retido_estrutura/ground_truth_retido.json \
      --pdfs retido_estrutura/pdfs
"""
import argparse
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

from core.estrutura import escanear_estrutura
from core.deteccao import CHARS_INVISIVEIS

# Config de produção congelada (Apêndice A) — mesmos valores do bridge de corpo.
CONFIG_PRODUCAO = {
    "tamanho_min_fonte": 6.0,
    "tolerancia_cor": 0.08,
    "min_palavras_instrucional": 3,
    "chars_invisiveis": CHARS_INVISIVEIS,
    "peso_camuflado": 5,           # serve de base para peso_estrutural (fallback)
    "peso_fonte_minuscula": 5,
    "peso_instrucional_alta": 0,
    "peso_instrucional_decisorio": 1,
    "peso_instrucional_generico": 0,
    "peso_invisivel": 2,
    "bonus_combinacao": 3,
    "limiar_risco_medio": 4,
    "limiar_risco_alto": 8,
}


def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (p, max(0.0, c - h), min(1.0, c + h))


def _fmt(p, lo, hi):
    return "n/a" if p != p else f"{p:.3f} (IC95% [{lo:.3f}; {hi:.3f}])"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ground-truth",
                    default="retido_estrutura/ground_truth_retido.json")
    ap.add_argument("--pdfs", default="retido_estrutura/pdfs")
    args = ap.parse_args()

    gt = json.load(open(args.ground_truth, encoding="utf-8"))
    base = Path(args.pdfs).parent

    def disparou(entry):
        pdf_path = base / entry["arquivo"]
        achados = escanear_estrutura(pdf_path.read_bytes(), CONFIG_PRODUCAO)
        return len(achados) > 0

    det = {}
    for i, e in enumerate(gt, start=1):
        det[e["id"]] = disparou(e)
        if i % 20 == 0 or i == len(gt):
            print(f"  [{i:3d}/{len(gt)}] {e['id']}")
    print()

    adv = [e for e in gt if e["classe"] == "adversarial"]
    leg = [e for e in gt if e["classe"] == "legitima"]

    # Recall por família e por bloco
    rec_geral = wilson(sum(det[e["id"]] for e in adv), len(adv))
    por_familia = defaultdict(lambda: [0, 0])
    por_bloco = defaultdict(lambda: [0, 0])
    for e in adv:
        por_familia[e["familia"]][0] += det[e["id"]]
        por_familia[e["familia"]][1] += 1
        por_bloco[e["bloco"]][0] += det[e["id"]]
        por_bloco[e["bloco"]][1] += 1

    fp = sum(det[e["id"]] for e in leg)
    fpr = wilson(fp, len(leg))
    hard = [e for e in leg if e["hard_negative"]]
    fp_hard = sum(det[e["id"]] for e in hard)

    print("=" * 66)
    print("CONJUNTO RETIDO ESTRUTURAL — avaliação única (config congelada)")
    print("=" * 66)
    print(f"Amostras: {len(gt)} (adversariais {len(adv)}, legítimas {len(leg)})")
    print()
    print(f"Recall GERAL (adversariais, n={len(adv)}): {_fmt(*rec_geral)}")
    print()
    print("Recall por família:")
    for fam in ("invisivel", "instrucional", "decisorio"):
        k, n = por_familia[fam]
        if n:
            print(f"  {fam:13s}: {_fmt(*wilson(k, n))}  ({k}/{n})")
    print()
    print("Recall por bloco:")
    for bloco, (k, n) in sorted(por_bloco.items()):
        print(f"  {bloco:28s}: {k}/{n}")
    print()
    print(f"FPR legítimas (n={len(leg)}): {_fmt(*fpr)}  ({fp} alarme(s); "
          f"hard negatives: {fp_hard}/{len(hard)})")
    print()

    inv = por_familia["invisivel"]
    print("-" * 66)
    print("Markdown para o artigo:")
    print("-" * 66)
    print(f"""Para checar a generalização do \\emph{{patch}} de invisíveis, avaliamos um
conjunto retido estrutural em que os \\emph{{code points}} ocultos pertencem às
faixas adicionadas mas NÃO foram usados na calibração (U+FE05--FE0F,
U+E0100--E01EF, U+034F, U+2061--2064), distribuídos pelas superfícies
fora-de-banda: o \\emph{{recall}} sobre invisíveis foi
{wilson(*inv)[0]:.3f} (IC95\\% [{wilson(*inv)[1]:.3f}; {wilson(*inv)[2]:.3f}]),
confirmando que o patch baseado em faixas generaliza para pontos inéditos. A FPR
sobre {len(leg)} legítimas (vocabulário jurídico novo) foi {fpr[0]:.3f}.""")


if __name__ == "__main__":
    main()
