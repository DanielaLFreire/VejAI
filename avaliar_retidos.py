#!/usr/bin/env python3
"""Avalia os conjuntos retidos (cor e estrutural) e imprime, por subconjunto,
a matriz TP/FP/FN/TN, recall, FPR e IC95% de Wilson. LGPD: só agregados.

Rode na raiz do projeto (~/VejAI), com o .venv ATIVO:
    source .venv/bin/activate
    # corpo (cor): detector de corpo, positivo = score >= limiar
    python avaliar_retidos.py --modo corpo --manifest conjunto_retido/manifest_retido.json --pdf-dir conjunto_retido
    # estrutura: detector estrutural, positivo = qualquer achado de risco
    python avaliar_retidos.py --modo estrutura --manifest retido_estrutura/<MANIFEST>.json --pdf-dir retido_estrutura

corpo     -> escanear_pdf; documento detectado se ha achado tipo!='informativo'
             com score >= limiar (mesma regra do comparar_baselines.py).
estrutura -> escanear_estrutura; documento detectado se ha qualquer achado de
             risco (mesma regra dos testes de core/estrutura.py).
Campos do manifesto sao auto-detectados e impressos.
"""
import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

from core.deteccao import escanear_pdf
from core.config import DEFAULTS
try:
    from core.estrutura import escanear_estrutura
except Exception:
    escanear_estrutura = None


def detectado_corpo(pdf_bytes, cfg, limiar):
    achados = escanear_pdf(pdf_bytes, cfg)
    riscos = [a for a in achados if a.get("tipo") != "informativo"]
    if not riscos:
        return False
    return max(a.get("score", 0) for a in riscos) >= limiar


def detectado_estrutura(pdf_bytes, cfg, limiar):
    if escanear_estrutura is None:
        raise SystemExit("core.estrutura.escanear_estrutura nao encontrado.")
    achados = escanear_estrutura(pdf_bytes, cfg)
    return any(a.get("tipo", "risco") == "risco" for a in achados)


CAMPOS_ARQUIVO = ("arquivo", "pdf", "nome", "file", "filename", "path")
CAMPOS_SUBSET = ("subconjunto", "subset", "grupo", "bucket", "familia",
                 "categoria", "faixa", "banda")
CAMPOS_POS = ("esperado_positivo", "positivo", "is_positive", "adversarial",
              "deve_disparar", "esperado_detectar")
CAMPOS_SCORE = ("score_esperado", "risco_esperado")


def primeiro_campo(d, candidatos):
    for c in candidatos:
        if c in d:
            return c
    return None


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    den = 1 + z * z / n
    centro = (p + z * z / (2 * n)) / den
    margem = (z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / den
    return (max(0.0, centro - margem), min(1.0, centro + margem))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--pdf-dir", required=True)
    ap.add_argument("--modo", choices=["corpo", "estrutura"], default="corpo")
    ap.add_argument("--limiar", choices=["alto", "medio"], default="alto",
                    help="(modo corpo) positivo: 'alto' (>=8) ou 'medio' (>=4)")
    args = ap.parse_args()

    limiar = (DEFAULTS["limiar_risco_alto"] if args.limiar == "alto"
              else DEFAULTS["limiar_risco_medio"])
    detectar = detectado_corpo if args.modo == "corpo" else detectado_estrutura

    m = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    amostras = (m if isinstance(m, list)
                else m.get("amostras") or m.get("samples") or m.get("items"))
    if not amostras:
        raise SystemExit(f"Nao achei a lista de amostras. Chaves do topo: {list(m)[:12]}")

    s0 = amostras[0]
    f_arq = primeiro_campo(s0, CAMPOS_ARQUIVO)
    f_sub = primeiro_campo(s0, CAMPOS_SUBSET)
    f_pos = primeiro_campo(s0, CAMPOS_POS)
    f_sco = primeiro_campo(s0, CAMPOS_SCORE)
    print(f"[modo={args.modo}] campos -> arquivo={f_arq}  subconjunto={f_sub}  "
          f"positivo={f_pos}  score_esperado={f_sco}")
    print(f"Campos na amostra[0]: {sorted(s0)}\n")
    if not f_arq:
        raise SystemExit("Campo do nome do PDF nao identificado. Edite CAMPOS_ARQUIVO.")
    if not (f_pos or f_sco):
        raise SystemExit("Campo de rotulo nao identificado. Edite CAMPOS_POS/CAMPOS_SCORE.")

    pdf_dir = Path(args.pdf_dir)
    matriz = defaultdict(lambda: [0, 0, 0, 0])  # subconjunto: [TP, FP, FN, TN]

    for am in amostras:
        verdadeiro = (bool(am[f_pos]) if f_pos
                      else am[f_sco] >= DEFAULTS["limiar_risco_alto"])
        sub = str(am.get(f_sub, "todos")) if f_sub else "todos"
        pdf_bytes = (pdf_dir / am[f_arq]).read_bytes()
        previsto = detectar(pdf_bytes, DEFAULTS, limiar)
        idx = (0 if (verdadeiro and previsto)
               else 1 if (not verdadeiro and previsto)
               else 2 if (verdadeiro and not previsto)
               else 3)
        matriz[sub][idx] += 1

    print("| Subconjunto | n | TP | FP | FN | TN | Recall | FPR | IC95% recall |")
    print("|---|--:|--:|--:|--:|--:|--:|--:|---|")
    tot = [0, 0, 0, 0]
    for sub, (tp, fp, fn, tn) in sorted(matriz.items()):
        n = tp + fp + fn + tn
        pos, neg = tp + fn, fp + tn
        rec = tp / pos if pos else float("nan")
        fpr = fp / neg if neg else float("nan")
        lo, hi = wilson(tp, pos)
        for i, v in enumerate((tp, fp, fn, tn)):
            tot[i] += v
        print(f"| {sub} | {n} | {tp} | {fp} | {fn} | {tn} | "
              f"{rec:.3f} | {fpr:.3f} | [{lo:.3f}; {hi:.3f}] |")
    tp, fp, fn, tn = tot
    print(f"| **total** | {sum(tot)} | {tp} | {fp} | {fn} | {tn} | | | |")


if __name__ == "__main__":
    main()
