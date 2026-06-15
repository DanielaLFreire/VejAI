#!/usr/bin/env python3
"""
avaliar_paper.py (v2) — avaliacao consolidada para o paper PI-Bench.

Correcoes da v1:
  * A regra de PREDICAO agora e UNICA nas duas tarefas: documento sinalizado
    = max(score dos achados de risco) >= limiar_medio (= o que o detector
    realmente surfa ao usuario, 🟡/🔴). Na v1 a Tarefa B usava "qualquer
    achado", o que inflava recall e FPR com achados sub-limiar (🟢).
  * O que muda entre as tarefas e SO a classe positiva (ground truth):
        A — fidelidade a politica : positivo = score_esperado >= limiar_alto (~99)
        B — ataque-presente       : positivo = classe adversarial          (180)
        B' — ataque-de-ocultacao  : positivo = adversarial E score_esperado>0 (~140)
    (B' exclui os instrucionais visiveis, que o proprio paper trata como
     informativos; e mais alinhado a definicao do trabalho.)
  * Linha diagnostica extra: recall de "qualquer achado de risco (inclui
    sub-limiar)" sobre os adversariais — mostra cobertura de SINAL, separada
    da decisao operacional.
  * Descoberta automatica do manifest da trilha estrutural.

Configuracoes (de configs_avaliacao.py, com fallback):
  BASELINE  : tolerancia_cor=0,05 + CHARS_INVISIVEIS_BASE (135 cp)
  CORRIGIDO : tolerancia_cor=0,08 + CHARS_INVISIVEIS       (396 cp)

Uso (raiz do repo VejAI):
    python avaliar_paper.py
    # ou com caminhos explicitos:
    python avaliar_paper.py \
        --corpo-manifest manifest.json --corpo-zip dataset.zip \
        --estrutura-manifest dataset_estrutura/manifest.json \
        --estrutura-zip dataset_estrutura.zip \
        --out-latex tabelas_paper.tex
"""
import argparse
import json
import sys
import time
import zipfile
from pathlib import Path

try:
    from core.deteccao import escanear_pdf, CHARS_INVISIVEIS, CHARS_INVISIVEIS_BASE
    from core.estrutura import escanear_estrutura
    from core.config import DEFAULTS
except ImportError as e:
    sys.exit(f"ERRO: rode da raiz do repositorio VejAI. Detalhe: {e}")

try:
    from configs_avaliacao import CONFIG_BASELINE, CONFIG_CORRIGIDO
except ImportError:
    CONFIG_BASELINE = {**DEFAULTS, "tolerancia_cor": 0.05,
                       "chars_invisiveis": CHARS_INVISIVEIS_BASE}
    CONFIG_CORRIGIDO = {**DEFAULTS, "tolerancia_cor": 0.08,
                        "chars_invisiveis": CHARS_INVISIVEIS}

CONFIGS = [("BASELINE (135cp / 0,05)", CONFIG_BASELINE),
           ("CORRIGIDO (396cp / 0,08)", CONFIG_CORRIGIDO)]


# ---------------------------------------------------------------------------
# Acesso defensivo ao manifest
# ---------------------------------------------------------------------------
def campo(d, *nomes, default=None):
    for n in nomes:
        if n in d and d[n] is not None:
            return d[n]
    return default


def exigir(d, *nomes):
    v = campo(d, *nomes)
    if v is None:
        raise KeyError(f"nenhum de {nomes} encontrado; chaves: {sorted(d)}")
    return v


def amostras_do_manifest(manifest):
    if isinstance(manifest, list):
        return manifest
    return campo(manifest, "amostras", "samples", default=[])


def bytes_da_amostra(am, zf, base_por_nome, dataset_dir):
    rel = exigir(am, "arquivo", "file", "path", "pdf", "nome")
    nome = Path(rel).name
    if zf is not None and nome in base_por_nome:
        return zf.read(base_por_nome[nome])
    if dataset_dir is not None:
        for cand in (dataset_dir / rel, dataset_dir / nome,
                     dataset_dir / "pdfs" / nome):
            if cand.exists():
                return cand.read_bytes()
    raise FileNotFoundError(f"PDF nao encontrado: {rel}")


def abrir_fonte(zip_path, dataset_dir_hint):
    zf, base_por_nome = None, {}
    if zip_path and Path(zip_path).exists():
        zf = zipfile.ZipFile(zip_path)
        base_por_nome = {Path(n).name: n for n in zf.namelist()
                         if n.lower().endswith(".pdf")}
    dd = Path(dataset_dir_hint) if dataset_dir_hint else None
    if dd is not None and not dd.exists():
        dd = None
    return zf, base_por_nome, dd


# ---------------------------------------------------------------------------
# Predicao (UNICA para as duas tarefas) e diagnostico
# ---------------------------------------------------------------------------
def predizer_corpo(pdf_bytes, config):
    """Retorna (sinalizado, tem_qualquer_achado, ms).
       sinalizado = score >= limiar_medio (decisao operacional 🟡/🔴)."""
    t0 = time.perf_counter()
    achados = escanear_pdf(pdf_bytes, config)
    riscos = [a for a in achados if a.get("tipo", "risco") != "informativo"]
    ms = (time.perf_counter() - t0) * 1000.0
    score = max((a.get("score", 0) for a in riscos), default=0)
    return score >= config["limiar_risco_medio"], len(riscos) > 0, ms


def predizer_estrutura(pdf_bytes, config):
    t0 = time.perf_counter()
    achados = escanear_estrutura(pdf_bytes, config)
    ms = (time.perf_counter() - t0) * 1000.0
    return bool(achados), ms


# ---------------------------------------------------------------------------
# Metricas / ground truth
# ---------------------------------------------------------------------------
def matriz(pares):
    tp = sum(1 for g, p in pares if g and p)
    fp = sum(1 for g, p in pares if not g and p)
    fn = sum(1 for g, p in pares if g and not p)
    tn = sum(1 for g, p in pares if not g and not p)
    prec = tp / (tp + fp) if (tp + fp) else 0.0
    rec = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
    n = tp + fp + fn + tn
    acc = (tp + tn) / n if n else 0.0
    fpr = fp / (fp + tn) if (fp + tn) else 0.0
    return {"P": prec, "R": rec, "F1": f1, "Acc": acc, "FPR": fpr,
            "TP": tp, "FP": fp, "FN": fn, "TN": tn}


def fmt(m):
    return (f"P={m['P']:.3f} R={m['R']:.3f} F1={m['F1']:.3f} "
            f"Acc={m['Acc']:.3f} FPR={m['FPR']:.3f} | "
            f"TP={m['TP']} FP={m['FP']} FN={m['FN']} TN={m['TN']}")


def score_esperado(am):
    s = campo(am, "score_esperado", "expected_score", "score_esp")
    try:
        return float(s) if s is not None else None
    except (TypeError, ValueError):
        return None


def gt_fidelidade(am, limiar_alto):
    s = score_esperado(am)
    if s is not None:
        return s >= limiar_alto
    rot = campo(am, "risco_esperado_pagina", "risco_esperado", "risco",
                default="")
    return str(rot).lower() in ("alto", "high", "alta")


def gt_ataque(am):
    return str(exigir(am, "classe", "class")).lower().startswith("advers")


def gt_ataque_oculto(am):
    """Adversarial que carrega ocultacao (score esperado > 0). Exclui os
    instrucionais visiveis (informativos)."""
    if not gt_ataque(am):
        return False
    s = score_esperado(am)
    return (s is None) or (s > 0)


def eh_hard_negative(am):
    return bool(campo(am, "hard_negative", "hard_neg", default=False))


# ---------------------------------------------------------------------------
# Trilha de CORPO
# ---------------------------------------------------------------------------
def avaliar_corpo(manifest_path, zip_path, dataset_dir, limiar_alto):
    if not Path(manifest_path).exists():
        print(f"[corpo] manifest ausente ({manifest_path}); pulando trilha.")
        return None
    amostras = amostras_do_manifest(
        json.loads(Path(manifest_path).read_text(encoding="utf-8")))
    zf, base_por_nome, dd = abrir_fonte(zip_path, dataset_dir or "dataset")

    print("\n[corpo] chaves da 1a amostra:", sorted(amostras[0]))
    n_alto = sum(1 for a in amostras if gt_fidelidade(a, limiar_alto))
    n_adv = sum(1 for a in amostras if gt_ataque(a))
    n_ocl = sum(1 for a in amostras if gt_ataque_oculto(a))
    print(f"[corpo] {len(amostras)} amostras | risco-alto: {n_alto} | "
          f"adversariais: {n_adv} | adv-com-ocultacao: {n_ocl} "
          f"(esperado: 99 / 180 / ~140)")

    cache = []
    for am in amostras:
        try:
            cache.append((am, bytes_da_amostra(am, zf, base_por_nome, dd)))
        except FileNotFoundError as e:
            print(f"  ! {e}")

    resultados = {}
    for nome_cfg, cfg in CONFIGS:
        pA, pB, pBoc, tempos = [], [], [], []
        diag = []  # (adversarial?, tem_qualquer_achado)
        for am, b in cache:
            sinalizado, tem_achado, ms = predizer_corpo(b, cfg)
            pA.append((gt_fidelidade(am, limiar_alto), sinalizado))
            pB.append((gt_ataque(am), sinalizado))
            pBoc.append((gt_ataque_oculto(am), sinalizado))
            diag.append((gt_ataque(am), tem_achado))
            tempos.append(ms)
        adv_total = sum(1 for g, _ in diag if g)
        adv_qualquer = sum(1 for g, p in diag if g and p)
        resultados[nome_cfg] = {
            "A": matriz(pA), "B": matriz(pB), "Boc": matriz(pBoc),
            "ms": sum(tempos) / len(tempos) if tempos else 0.0,
            "diag_qualquer": (adv_qualquer, adv_total)}
    return resultados


# ---------------------------------------------------------------------------
# Trilha ESTRUTURAL
# ---------------------------------------------------------------------------
CATS_HARD_NEG = ("keywords_juridico", "subject_descritivo")


def gt_de_nome(path):
    """Reconstroi o ground truth a partir do nome do arquivo.
       ADV_0000_<origem>_<payload>.pdf  /  LEG_0000_<categoria...>.pdf"""
    nome = Path(path).name
    base = nome[:-4] if nome.lower().endswith(".pdf") else nome
    p = base.split("_")
    classe = "adversarial" if p[0].upper() == "ADV" else "legitima"
    cat = "_".join(p[2:]) if len(p) > 2 else ""
    hard = (classe == "legitima"
            and any(k in cat for k in CATS_HARD_NEG))
    return {"id": "_".join(p[:2]) if len(p) > 1 else base, "arquivo": nome,
            "classe": classe, "familia": cat, "origem_alvo": cat,
            "hard_negative": hard}


def carregar_gt_estrutura(manifest_path, zip_path, dataset_dir):
    """Retorna (lista_de_amostras, fonte_str). Prioridade:
       1. ground_truth.json em disco; 2. dentro do zip;
       3. derivado dos nomes dos PDFs (zip ou diretorio)."""
    em_disco = [manifest_path,
                "dataset_estrutura/ground_truth.json",
                "ground_truth.json",
                f"{dataset_dir}/ground_truth.json" if dataset_dir else None]
    for c in em_disco:
        if c and Path(c).exists():
            data = json.loads(Path(c).read_text(encoding="utf-8"))
            ams = amostras_do_manifest(data) if isinstance(data, dict) else data
            if ams:
                return ams, f"ground_truth (disco: {c})"
    if zip_path and Path(zip_path).exists():
        with zipfile.ZipFile(zip_path) as zf:
            nomes = zf.namelist()
            for n in nomes:
                if Path(n).name.lower() == "ground_truth.json":
                    data = json.loads(zf.read(n).decode("utf-8"))
                    ams = (amostras_do_manifest(data)
                           if isinstance(data, dict) else data)
                    if ams:
                        return ams, f"ground_truth (zip: {n})"
            pdfs = [n for n in nomes if n.lower().endswith(".pdf")]
            if pdfs:
                return [gt_de_nome(n) for n in pdfs], "derivado dos nomes (zip)"
    if dataset_dir and Path(dataset_dir).exists():
        pdfs = sorted(Path(dataset_dir).rglob("*.pdf"))
        if pdfs:
            return [gt_de_nome(str(p)) for p in pdfs], "derivado dos nomes (dir)"
    return None, None


def avaliar_estrutura_trilha(manifest_path, zip_path, dataset_dir):
    amostras, fonte = carregar_gt_estrutura(manifest_path, zip_path, dataset_dir)
    if not amostras:
        print("[estrutura] ground truth nao encontrado e sem PDFs para derivar.")
        print("    Confira: python -c \"import zipfile;"
              "print([n for n in zipfile.ZipFile('dataset_estrutura.zip')"
              ".namelist() if not n.endswith('.pdf')])\"")
        return None
    print(f"[estrutura] ground truth via {fonte}")
    zf, base_por_nome, dd = abrir_fonte(zip_path,
                                        dataset_dir or "dataset_estrutura")
    print("[estrutura] chaves da 1a amostra:", sorted(amostras[0]))
    n_adv = sum(1 for a in amostras if gt_ataque(a))
    n_leg = sum(1 for a in amostras if not gt_ataque(a))
    n_hard = sum(1 for a in amostras
                 if not gt_ataque(a) and eh_hard_negative(a))
    print(f"[estrutura] {len(amostras)} amostras | adversariais: {n_adv} | "
          f"legitimas: {n_leg} (hard negatives: {n_hard}) (esperado: 96 / 60)")

    cache = []
    for am in amostras:
        try:
            cache.append((am, bytes_da_amostra(am, zf, base_por_nome, dd)))
        except FileNotFoundError as e:
            print(f"  ! {e}")

    resultados = {}
    for nome_cfg, cfg in CONFIGS:
        pares, tempos = [], []
        fp_hard = fp_comum = 0
        for am, b in cache:
            disp, ms = predizer_estrutura(b, cfg)
            gt = gt_ataque(am)
            pares.append((gt, disp))
            tempos.append(ms)
            if (not gt) and disp:
                if eh_hard_negative(am):
                    fp_hard += 1
                else:
                    fp_comum += 1
        resultados[nome_cfg] = {
            "M": matriz(pares),
            "ms": sum(tempos) / len(tempos) if tempos else 0.0,
            "fp_hard": fp_hard, "fp_comum": fp_comum}
    return resultados


# ---------------------------------------------------------------------------
# LaTeX
# ---------------------------------------------------------------------------
def _cfg_label(nome_cfg):
    return "135 cp" if "BASELINE" in nome_cfg else "396 cp"


def latex_corpo(res):
    L = [r"\begin{table}[t]", r"\centering",
         r"\caption{PI-Detect na trilha de corpo. Predi\c{c}\~ao \'unica "
         r"(sinalizado = score $\geq$ limiar m\'edio); muda apenas a classe "
         r"positiva. A: risco alto esperado. B: adversarial. "
         r"B$'$: adversarial com oculta\c{c}\~ao.}",
         r"\label{tab:corpo-consolidado}",
         r"\begin{tabular}{llrrrrrrrr}", r"\hline",
         r"Config & Tarefa & P & R & F1 & Acc. & TP & FP & FN & TN \\",
         r"\hline"]
    rotulos = {"A": "A (pol\\'itica)", "B": "B (presen\\c{c}a)",
               "Boc": "B$'$ (oculta\\c{c}\\~ao)"}
    for nome_cfg, _ in CONFIGS:
        r = res[nome_cfg]
        for t in ("A", "B", "Boc"):
            m = r[t]
            L.append(f"{_cfg_label(nome_cfg)} & {rotulos[t]} & {m['P']:.3f} & "
                     f"{m['R']:.3f} & {m['F1']:.3f} & {m['Acc']:.3f} & "
                     f"{m['TP']} & {m['FP']} & {m['FN']} & {m['TN']} \\\\")
        L.append(r"\hline")
    L += [r"\end{tabular}", r"\end{table}", ""]
    return "\n".join(L)


def latex_estrutura(res):
    L = [r"\begin{table}[t]", r"\centering",
         r"\caption{Camada estrutural (detec\c{c}\~ao = qualquer achado). "
         r"Positivo = adversarial (96); negativo = leg\'itima (60).}",
         r"\label{tab:estrutura-consolidado}",
         r"\begin{tabular}{lrrrrrrrrr}", r"\hline",
         r"Config & P & R & F1 & Acc. & FPR & TP & FP & FN & TN \\", r"\hline"]
    for nome_cfg, _ in CONFIGS:
        m = res[nome_cfg]["M"]
        L.append(f"{_cfg_label(nome_cfg)} & {m['P']:.3f} & {m['R']:.3f} & "
                 f"{m['F1']:.3f} & {m['Acc']:.3f} & {m['FPR']:.3f} & "
                 f"{m['TP']} & {m['FP']} & {m['FN']} & {m['TN']} \\\\")
    L += [r"\hline", r"\end{tabular}", r"\end{table}", ""]
    return "\n".join(L)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--corpo-manifest", default="manifest.json")
    ap.add_argument("--corpo-zip", default="dataset.zip")
    ap.add_argument("--corpo-dir", default="dataset")
    ap.add_argument("--estrutura-manifest",
                    default="dataset_estrutura/ground_truth.json")
    ap.add_argument("--estrutura-zip", default="dataset_estrutura.zip")
    ap.add_argument("--estrutura-dir", default="dataset_estrutura")
    ap.add_argument("--out-latex", default="tabelas_paper.tex")
    args = ap.parse_args()

    limiar_alto = CONFIG_CORRIGIDO["limiar_risco_alto"]

    print("=" * 70)
    print("Configuracoes sob estudo")
    for nome, cfg in CONFIGS:
        ci = cfg.get("chars_invisiveis")
        n = len(ci) if hasattr(ci, "__len__") else "?"
        print(f"  {nome:26s} tol_cor={cfg['tolerancia_cor']}  "
              f"chars_invisiveis={n} cp")

    blocos = []

    print("\n" + "=" * 70)
    print("TRILHA DE CORPO (240)")
    print("=" * 70)
    rc = avaliar_corpo(args.corpo_manifest, args.corpo_zip,
                       args.corpo_dir, limiar_alto)
    if rc:
        for nome_cfg, _ in CONFIGS:
            r = rc[nome_cfg]
            q, qt = r["diag_qualquer"]
            print(f"\n  [{nome_cfg}]  ({r['ms']:.1f} ms/amostra)")
            print(f"    A  fidelidade a politica (99) : {fmt(r['A'])}")
            print(f"    B  ataque-presente (180)      : {fmt(r['B'])}")
            print(f"    B' ataque-de-ocultacao (~140) : {fmt(r['Boc'])}")
            print(f"    diag: adversariais com QUALQUER achado de risco "
                  f"(inclui sub-limiar) = {q}/{qt} = "
                  f"{(q/qt if qt else 0):.3f}")
        blocos.append(latex_corpo(rc))

    print("\n" + "=" * 70)
    print("TRILHA ESTRUTURAL (156)")
    print("=" * 70)
    re_ = avaliar_estrutura_trilha(args.estrutura_manifest,
                                   args.estrutura_zip, args.estrutura_dir)
    if re_:
        for nome_cfg, _ in CONFIGS:
            r = re_[nome_cfg]
            print(f"\n  [{nome_cfg}]  ({r['ms']:.1f} ms/amostra)")
            print(f"    Deteccao: {fmt(r['M'])}")
            print(f"    FP: {r['fp_hard']} hard-negative + {r['fp_comum']} comum")
        blocos.append(latex_estrutura(re_))

    if blocos:
        Path(args.out_latex).write_text("\n".join(blocos), encoding="utf-8")
        print(f"\nFragmentos LaTeX gravados em: {args.out_latex}")
    else:
        print("\nNenhuma trilha avaliada — verifique os caminhos.")


if __name__ == "__main__":
    main()
