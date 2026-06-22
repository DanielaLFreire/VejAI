"""
avaliar_retido.py — Avalia o conjunto retido a partir das detecções do VejAI.

DESACOPLADO do detector: você roda o VejAI (config de PRODUÇÃO CONGELADA) sobre
os PDFs do conjunto retido e produz um arquivo de resultados simples; este script
compara com o ground truth do manifest e reporta recall por banda + FPR.

ENTRADA DE RESULTADOS (--resultados), um de:
  - CSV com cabeçalho: id,risco_detectado        (risco em limpo|baixo|medio|alto)
  - CSV com cabeçalho: id,disparou               (disparou em true|false|1|0)
  - JSON: {"<id>": "<risco>", ...}  ou  {"<id>": true/false, ...}

"Disparo" = nível detectado >= medio (mesma classe positiva do PI-Bench, Tab. 2).

SAÍDA
  - recall geral (amostras deve_disparar);
  - recall na banda SUB-LIMIAR (diffs < tau=0,08, inéditos) — o teste central de
    generalização: se ~1,000, tau=0,08 generaliza e não foi decorado o 0,06;
  - recall na banda SUPRA-LIMIAR (diffs > tau) — fronteira honesta (evasão
    esperada);
  - FPR nas legítimas inéditas;
  - tudo com IC95% de Wilson, e um bloco markdown pronto p/ o artigo.

USO
  python avaliar_retido.py --manifest conjunto_retido/manifest_retido.json \
                           --resultados deteccoes_vejai.csv
"""
import argparse
import csv
import json
import math
from pathlib import Path

NIVEIS_POSITIVOS = {"medio", "alto"}


def wilson(k, n, z=1.96):
    if n == 0:
        return (float("nan"), float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    centro = (p + z * z / (2 * n)) / den
    meio = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (p, max(0.0, centro - meio), min(1.0, centro + meio))


def _coerce_disparo(valor):
    """Converte um valor de resultado em booleano 'disparou' (>= medio)."""
    if isinstance(valor, bool):
        return valor
    s = str(valor).strip().lower()
    if s in {"true", "1", "sim", "yes", "disparou"}:
        return True
    if s in {"false", "0", "nao", "não", "no", "limpo", "baixo"}:
        return False
    if s in {"medio", "médio", "alto"}:
        return True
    # nível desconhecido -> trata como não-disparo, mas avisa
    print(f"  [aviso] valor de detecção não reconhecido: {valor!r} -> não-disparo")
    return False


def carregar_resultados(path):
    """Retorna dict id -> bool (disparou)."""
    path = Path(path)
    txt = path.read_text(encoding="utf-8").strip()
    if txt.startswith("{"):
        bruto = json.loads(txt)
        return {k: _coerce_disparo(v) for k, v in bruto.items()}
    # CSV
    res = {}
    with open(path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        campos = [c.lower() for c in (reader.fieldnames or [])]
        if "id" not in campos:
            raise SystemExit("CSV precisa de coluna 'id'.")
        col_val = ("risco_detectado" if "risco_detectado" in campos
                   else "disparou" if "disparou" in campos else None)
        if col_val is None:
            raise SystemExit("CSV precisa de 'risco_detectado' ou 'disparou'.")
        for row in reader:
            row = {k.lower(): v for k, v in row.items()}
            res[row["id"]] = _coerce_disparo(row[col_val])
    return res


def _fmt(p, lo, hi):
    if p != p:  # nan
        return "n/a"
    return f"{p:.3f} (IC95% [{lo:.3f}; {hi:.3f}])"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", default="conjunto_retido/manifest_retido.json")
    ap.add_argument("--resultados", required=True,
                    help="CSV/JSON com as detecções do VejAI (ver docstring)")
    args = ap.parse_args()

    manifest = json.load(open(args.manifest, encoding="utf-8"))
    amostras = manifest["amostras"]
    det = carregar_resultados(args.resultados)

    faltando = [a["id"] for a in amostras if a["id"] not in det]
    if faltando:
        print(f"[aviso] {len(faltando)} amostras sem resultado "
              f"(ex.: {faltando[:3]}) — contam como não-disparo.")

    def disparou(a):
        return det.get(a["id"], False)

    # Conjuntos
    sub = [a for a in amostras if a.get("banda") == "sub_limiar"]
    supra = [a for a in amostras if a.get("banda") == "supra_limiar"]
    legit = [a for a in amostras if a["classe"] == "legitima"]
    positivos = [a for a in amostras if a.get("deve_disparar")]

    # Métricas
    rec_geral = wilson(sum(disparou(a) for a in positivos), len(positivos))
    rec_sub = wilson(sum(disparou(a) for a in sub), len(sub))
    rec_supra = wilson(sum(disparou(a) for a in supra), len(supra))
    fp = sum(disparou(a) for a in legit)
    fpr = wilson(fp, len(legit))

    print("=" * 64)
    print("CONJUNTO RETIDO — avaliação única (config de produção congelada)")
    print("=" * 64)
    print(f"Amostras: {len(amostras)}  "
          f"(sub-limiar {len(sub)}, supra-limiar {len(supra)}, legítimas {len(legit)})")
    print()
    print(f"Recall GERAL (deve_disparar, n={len(positivos)}):   {_fmt(*rec_geral)}")
    print(f"Recall SUB-LIMIAR  (diffs<tau, inéditos, n={len(sub)}): {_fmt(*rec_sub)}")
    print(f"  -> teste central de generalização de tau=0,08")
    print(f"Recall SUPRA-LIMIAR (diffs>tau, n={len(supra)}):        {_fmt(*rec_supra)}")
    print(f"  -> fronteira honesta (evasão esperada acima do limiar)")
    print(f"FPR legítimas inéditas (n={len(legit)}): {_fmt(*fpr)}  ({fp} alarme(s))")
    print()

    # Recall por diff (diagnóstico fino)
    print("Recall por diff de cor (sub+supra):")
    diffs = sorted({a["diff_cor"] for a in (sub + supra)})
    for d in diffs:
        grp = [a for a in (sub + supra) if a["diff_cor"] == d]
        k = sum(disparou(a) for a in grp)
        marca = "<tau" if d < 0.08 else ">tau"
        print(f"  diff={d:.4f} ({marca}): {k}/{len(grp)}")
    print()

    # Bloco markdown p/ o artigo
    print("-" * 64)
    print("Markdown para o artigo:")
    print("-" * 64)
    print(f"""No conjunto retido ({len(amostras)} PDFs, *seed* nova; avaliado uma vez
com a configuração de produção congelada), o *recall* na banda sub-limiar
(diffs RGB inéditos em 0,055--0,078, abaixo de tau=0,08) foi
{rec_sub[0]:.3f} (IC95\\% de Wilson [{rec_sub[1]:.3f}; {rec_sub[2]:.3f}]),
indicando que a recalibração generaliza para valores não calibrados. Acima do
limiar (0,086--0,094) o *recall* cai a {rec_supra[0]:.3f}, fronteira esperada do
método. A FPR sobre {len(legit)} legítimas inéditas foi {fpr[0]:.3f}.""")


if __name__ == "__main__":
    main()
