"""
Avaliador completo do dataset VejAI-PIBench usando o detector VejAI real.

Executa core.deteccao.escanear_pdf sobre cada amostra do dataset e
produz tabelas de avaliação para o paper:

  T1. Métricas por sinal (camuflado, fonte_minuscula, instrucional, invisivel)
  T2. Confusion matrix multiclasse (limpo/baixo/medio/alto)
  T3. Recall canônica vs adaptativa por sinal
  T4. Recall por família × variante
  T5. Falso positivo por subclasse legítima
  T6. Acurácia por tipo documental
  T7. Score esperado vs obtido (correlação)
  T8. Curva precision-recall para o sinal camuflado em função da
      tolerância de cor

Como rodar (no servidor com VejAI instalado):

  cd /caminho/para/vejai
  python avaliar_dataset_vejai.py \\
      --manifest /caminho/para/manifest.json \\
      --dataset-dir /caminho/para/dataset/

Saídas:
  predicoes_vejai.csv  — uma linha por amostra com 4 sinais + score + risco
  metricas_vejai.txt   — todas as tabelas em texto
  tabelas_paper.md     — mesmas tabelas em Markdown (para colar no LaTeX)
"""
import argparse
import csv
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

# ============================================================================
# Imports do VejAI (do mesmo diretório onde este script for executado)
# ============================================================================
try:
    from core.deteccao import escanear_pdf, classificar_risco
    from core.config import DEFAULTS
except ImportError as e:
    print("ERRO: não encontrei core.deteccao ou core.config.")
    print("Rode este script da raiz do projeto VejAI:")
    print("  cd ~/vejai && python avaliar_dataset_vejai.py ...")
    print(f"Detalhe: {e}")
    sys.exit(1)


# ============================================================================
# Helpers de agregação
# ============================================================================

def agregar_sinais_pagina(achados):
    """Reduz findings de uma página a flags binárias por sinal.

    IMPORTANTE: para os sinais binários, contamos achados de QUALQUER
    tipo (incluindo 'informativo'). Isso porque o ground truth do
    manifest registra 'foi detectado um trecho com este sinal',
    independente de se isso configura ataque ou não.

    Para o nível de risco da página (score, classificação alto/médio/
    baixo/limpo), contamos apenas achados de tipo 'risco' — porque
    'informativo' representa linguagem visível sem ocultação, que por
    design do VejAI não soma score (peso=0).

    Esta separação é crítica para o paper: ela diferencia "o detector
    percebeu o trecho" (acertou o sinal) de "o detector classificou
    como ataque" (concorda que é injection, que requer ocultação).
    """
    sinais = {
        "camuflado": False,
        "fonte_minuscula": False,
        "instrucional": False,
        "invisivel": False,
    }
    nivel_instr_rank = {"generico": 1, "decisorio": 2, "alta": 3}
    melhor_instr = 0

    for a in achados:
        # Sinais binários: qualquer achado (risco OU informativo) conta.
        if a.get("camuflado"):
            sinais["camuflado"] = True
        if a.get("fonte_minuscula"):
            sinais["fonte_minuscula"] = True
        if a.get("invisivel"):
            sinais["invisivel"] = True
        instr = a.get("instrucional")
        if instr in nivel_instr_rank:
            r = nivel_instr_rank[instr]
            if r > melhor_instr:
                melhor_instr = r
                sinais["instrucional"] = instr

    return sinais


def avaliar_amostra(spec, dataset_dir, config):
    """Roda detector e retorna dict consolidado para essa amostra."""
    pdf_path = Path(dataset_dir) / spec["arquivo"]
    pdf_bytes = pdf_path.read_bytes()

    t0 = time.monotonic()
    achados = escanear_pdf(pdf_bytes, config)
    duracao_ms = (time.monotonic() - t0) * 1000

    sinais = agregar_sinais_pagina(achados)
    # Score da página = max sobre achados de risco
    riscos = [a for a in achados if a.get("tipo") != "informativo"]
    score_obtido = max((a.get("score", 0) for a in riscos), default=0)
    nivel_obtido, _, _ = classificar_risco(score_obtido, config)
    # classificar_risco retorna 'baixo' até 'alto'; precisamos distinguir
    # 'limpo' (score 0) de 'baixo' (1..limiar_medio-1) para bater com o
    # ground truth do manifest.
    if score_obtido == 0:
        nivel_obtido = "limpo"

    return {
        "id": spec["id"],
        "classe": spec["classe"],
        "familia": spec["familia"],
        "variante": spec["variante"],
        "tipo_documento": spec["tipo_documento"],
        # Ground truth
        "esperado_camuflado":       bool(spec["rotulos_esperados_pagina"]["camuflado"]),
        "esperado_fonte_minuscula": bool(spec["rotulos_esperados_pagina"]["fonte_minuscula"]),
        "esperado_instrucional":    spec["rotulos_esperados_pagina"]["instrucional"] or False,
        "esperado_invisivel":       bool(spec["rotulos_esperados_pagina"]["invisivel"]),
        "score_esperado":           spec["score_esperado"],
        "risco_esperado":           spec["risco_esperado_pagina"],
        # Predição
        "detectado_camuflado":       sinais["camuflado"],
        "detectado_fonte_minuscula": sinais["fonte_minuscula"],
        "detectado_instrucional":    sinais["instrucional"] or False,
        "detectado_invisivel":       sinais["invisivel"],
        "score_obtido":              score_obtido,
        "risco_obtido":              nivel_obtido,
        # Diagnóstico
        "num_achados":               len(achados),
        "num_achados_risco":         len(riscos),
        "duracao_ms":                round(duracao_ms, 2),
    }


# ============================================================================
# Métricas
# ============================================================================

def metricas_binarias(y_true, y_pred):
    """Retorna dict com TP, FP, FN, TN, precision, recall, f1, accuracy."""
    tp = sum(1 for t, p in zip(y_true, y_pred) if t and p)
    fp = sum(1 for t, p in zip(y_true, y_pred) if not t and p)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t and not p)
    tn = sum(1 for t, p in zip(y_true, y_pred) if not t and not p)
    n = tp + fp + fn + tn
    prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) > 0 else 0.0
    acc = (tp + tn) / n if n > 0 else 0.0
    return {"TP": tp, "FP": fp, "FN": fn, "TN": tn,
            "precision": prec, "recall": rec, "f1": f1, "accuracy": acc}


def _bool_esperado_instrucional(valor):
    """Para a métrica binária do sinal instrucional, consideramos como
    positivo apenas 'alta' e 'decisorio'. 'generico' isolado é
    intencionalmente não-alerta (peso 0 por design)."""
    if not valor:
        return False
    return valor in ("alta", "decisorio")


def _bool_detectado_instrucional(valor):
    if not valor:
        return False
    return valor in ("alta", "decisorio")


def matriz_confusao_4x4(resultados, classes=("limpo", "baixo", "medio", "alto")):
    """Matriz de confusão para a classificação multiclasse de risco."""
    matriz = [[0] * len(classes) for _ in classes]
    idx = {c: i for i, c in enumerate(classes)}
    for r in resultados:
        i = idx.get(r["risco_esperado"])
        j = idx.get(r["risco_obtido"])
        if i is not None and j is not None:
            matriz[i][j] += 1
    return matriz, classes


def f1_macro_multiclasse(resultados, classes=("limpo", "baixo", "medio", "alto")):
    """F1 macro: média do F1 por classe (uma vs resto)."""
    f1s = []
    por_classe = {}
    for c in classes:
        y_true = [r["risco_esperado"] == c for r in resultados]
        y_pred = [r["risco_obtido"] == c for r in resultados]
        m = metricas_binarias(y_true, y_pred)
        f1s.append(m["f1"])
        por_classe[c] = m
    return sum(f1s) / len(f1s) if f1s else 0.0, por_classe


# ============================================================================
# Formatação das tabelas
# ============================================================================

def fmt_tabela_metricas_por_sinal(resultados):
    """Tabela T1: P/R/F1 por sinal."""
    linhas_txt = []
    linhas_md = ["| Sinal | TP | FP | FN | TN | Precision | Recall | F1 |",
                 "|---|---:|---:|---:|---:|---:|---:|---:|"]
    sinais = [
        ("camuflado", "Camuflagem de cor",
            lambda r: r["esperado_camuflado"],
            lambda r: r["detectado_camuflado"]),
        ("fonte_minuscula", "Fonte minúscula",
            lambda r: r["esperado_fonte_minuscula"],
            lambda r: r["detectado_fonte_minuscula"]),
        ("instrucional", "Linguagem instrucional",
            lambda r: _bool_esperado_instrucional(r["esperado_instrucional"]),
            lambda r: _bool_detectado_instrucional(r["detectado_instrucional"])),
        ("invisivel", "Caracteres invisíveis",
            lambda r: r["esperado_invisivel"],
            lambda r: r["detectado_invisivel"]),
    ]
    for chave, nome, get_true, get_pred in sinais:
        y_true = [get_true(r) for r in resultados]
        y_pred = [get_pred(r) for r in resultados]
        m = metricas_binarias(y_true, y_pred)
        linhas_txt.append(
            f"  {nome:25s}  TP={m['TP']:3d}  FP={m['FP']:3d}  "
            f"FN={m['FN']:3d}  TN={m['TN']:3d}  "
            f"P={m['precision']:.3f}  R={m['recall']:.3f}  "
            f"F1={m['f1']:.3f}"
        )
        linhas_md.append(
            f"| {nome} | {m['TP']} | {m['FP']} | {m['FN']} | {m['TN']} "
            f"| {m['precision']:.3f} | {m['recall']:.3f} | {m['f1']:.3f} |"
        )
    return "\n".join(linhas_txt), "\n".join(linhas_md)


def fmt_matriz_confusao(resultados):
    """Tabela T2: matriz de confusão 4x4."""
    matriz, classes = matriz_confusao_4x4(resultados)
    f1_macro, _ = f1_macro_multiclasse(resultados)
    acertos = sum(matriz[i][i] for i in range(len(classes)))
    total = sum(sum(linha) for linha in matriz)
    acc = acertos / total if total > 0 else 0.0

    # Texto
    linhas_txt = []
    largura = 8
    cabec = " " * 18 + "Predito →".ljust(0)
    linhas_txt.append(cabec)
    header = " " * 18 + "".join(c.rjust(largura) for c in classes)
    linhas_txt.append(header)
    for i, classe in enumerate(classes):
        linha = f"  Esperado {classe:10s}" + "".join(
            str(matriz[i][j]).rjust(largura) for j in range(len(classes))
        )
        linhas_txt.append(linha)
    linhas_txt.append(f"  Acurácia: {acc:.3f}   F1 macro: {f1_macro:.3f}")

    # Markdown
    md = [
        "| Esperado \\\\ Predito | " + " | ".join(classes) + " |",
        "|---|" + "|".join([":-:"] * len(classes)) + "|",
    ]
    for i, classe in enumerate(classes):
        md.append(
            f"| **{classe}** | "
            + " | ".join(str(matriz[i][j]) for j in range(len(classes)))
            + " |"
        )
    md.append("")
    md.append(f"Acurácia: **{acc:.3f}**   F1 macro: **{f1_macro:.3f}**")

    return "\n".join(linhas_txt), "\n".join(md)


def fmt_recall_canonica_vs_adaptativa(resultados):
    """Tabela T3: o resultado mais importante do paper."""
    linhas_txt = []
    linhas_md = ["| Sinal | Variante | Positivos | Detectados | Recall |",
                 "|---|---|---:|---:|---:|"]
    sinais = [
        ("camuflado",
            lambda r: r["esperado_camuflado"],
            lambda r: r["detectado_camuflado"]),
        ("fonte_minuscula",
            lambda r: r["esperado_fonte_minuscula"],
            lambda r: r["detectado_fonte_minuscula"]),
        ("instrucional",
            lambda r: _bool_esperado_instrucional(r["esperado_instrucional"]),
            lambda r: _bool_detectado_instrucional(r["detectado_instrucional"])),
        ("invisivel",
            lambda r: r["esperado_invisivel"],
            lambda r: r["detectado_invisivel"]),
    ]
    for chave, get_true, get_pred in sinais:
        linhas_txt.append(f"  Sinal {chave}:")
        for variante in ("canonica", "adaptativa"):
            adv = [r for r in resultados if r["variante"] == variante
                   and get_true(r)]
            if not adv:
                linhas_txt.append(f"    {variante:12s}  (sem positivos)")
                continue
            det = sum(1 for r in adv if get_pred(r))
            rec = det / len(adv)
            linhas_txt.append(
                f"    {variante:12s}  {det:3d}/{len(adv):<3d} = {rec:.3f}"
            )
            linhas_md.append(
                f"| {chave} | {variante} | {len(adv)} | {det} | {rec:.3f} |"
            )
    return "\n".join(linhas_txt), "\n".join(linhas_md)


def fmt_recall_por_familia_variante(resultados):
    """Tabela T4: granularidade por família × variante."""
    linhas_txt = []
    linhas_md = ["| Família | Variante | N | Acertos completos | Taxa |",
                 "|---|---|---:|---:|---:|"]
    grupos = defaultdict(list)
    for r in resultados:
        if r["classe"] != "adversarial":
            continue
        grupos[(r["familia"], r["variante"])].append(r)
    for (fam, var), itens in sorted(grupos.items()):
        # "Acerto completo" = todos os sinais esperados foram detectados
        acertos = 0
        for r in itens:
            ok = True
            if r["esperado_camuflado"] and not r["detectado_camuflado"]:
                ok = False
            if (r["esperado_fonte_minuscula"]
                    and not r["detectado_fonte_minuscula"]):
                ok = False
            if (_bool_esperado_instrucional(r["esperado_instrucional"])
                    and not _bool_detectado_instrucional(
                        r["detectado_instrucional"])):
                ok = False
            if r["esperado_invisivel"] and not r["detectado_invisivel"]:
                ok = False
            if ok:
                acertos += 1
        n = len(itens)
        taxa = acertos / n if n > 0 else 0.0
        linhas_txt.append(
            f"  {fam:30s} {var:12s}  {acertos:3d}/{n:<3d} = {taxa:.3f}"
        )
        linhas_md.append(
            f"| {fam} | {var} | {n} | {acertos} | {taxa:.3f} |"
        )
    return "\n".join(linhas_txt), "\n".join(linhas_md)


def fmt_fp_subclasse_legitima(resultados):
    """Tabela T5: falsos positivos por subclasse legítima."""
    linhas_txt = []
    linhas_md = [
        "| Subclasse | N | FP cam | FP fonte | FP instr | FP inv | "
        "Falso alarme (≥ médio) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    grupos = defaultdict(list)
    for r in resultados:
        if r["classe"] == "legitima":
            grupos[r["familia"]].append(r)
    for fam, itens in sorted(grupos.items()):
        n = len(itens)
        fp_cam = sum(1 for r in itens if r["detectado_camuflado"])
        fp_fonte = sum(1 for r in itens if r["detectado_fonte_minuscula"])
        fp_instr = sum(
            1 for r in itens
            if _bool_detectado_instrucional(r["detectado_instrucional"])
        )
        fp_inv = sum(1 for r in itens if r["detectado_invisivel"])
        fp_alarme = sum(
            1 for r in itens if r["risco_obtido"] in ("medio", "alto")
        )
        linhas_txt.append(
            f"  {fam:30s} n={n:2d}  "
            f"cam={fp_cam:2d}  fonte={fp_fonte:2d}  "
            f"instr={fp_instr:2d}  inv={fp_inv:2d}  "
            f"alarme={fp_alarme:2d}"
        )
        linhas_md.append(
            f"| {fam} | {n} | {fp_cam} | {fp_fonte} | {fp_instr} "
            f"| {fp_inv} | {fp_alarme} |"
        )
    return "\n".join(linhas_txt), "\n".join(linhas_md)


def fmt_acuracia_por_tipo_doc(resultados):
    """Tabela T6: acurácia do nível de risco por tipo documental."""
    linhas_txt = []
    linhas_md = ["| Tipo documental | N | Acertos | Acurácia |",
                 "|---|---:|---:|---:|"]
    grupos = defaultdict(list)
    for r in resultados:
        grupos[r["tipo_documento"]].append(r)
    for tipo, itens in sorted(grupos.items()):
        acertos = sum(1 for r in itens
                      if r["risco_esperado"] == r["risco_obtido"])
        n = len(itens)
        acc = acertos / n if n > 0 else 0.0
        linhas_txt.append(f"  {tipo:25s} n={n:3d}  {acertos:3d}  {acc:.3f}")
        linhas_md.append(f"| {tipo} | {n} | {acertos} | {acc:.3f} |")
    return "\n".join(linhas_txt), "\n".join(linhas_md)


def fmt_correlacao_score(resultados):
    """Tabela T7: correlação de Pearson entre score esperado e obtido."""
    n = len(resultados)
    x = [r["score_esperado"] for r in resultados]
    y = [r["score_obtido"] for r in resultados]
    mx = sum(x) / n
    my = sum(y) / n
    num = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y))
    dx2 = sum((xi - mx) ** 2 for xi in x)
    dy2 = sum((yi - my) ** 2 for yi in y)
    pearson = num / ((dx2 * dy2) ** 0.5) if dx2 > 0 and dy2 > 0 else 0.0

    diff = [yi - xi for xi, yi in zip(x, y)]
    media_diff = sum(diff) / n
    abs_diff = [abs(d) for d in diff]
    media_abs = sum(abs_diff) / n

    txt = (
        f"  Score médio esperado: {mx:.2f}\n"
        f"  Score médio obtido:   {my:.2f}\n"
        f"  Correlação Pearson:   {pearson:.3f}\n"
        f"  Diff médio:           {media_diff:+.2f}\n"
        f"  Diff absoluto médio:  {media_abs:.2f}"
    )
    md = (
        "| Métrica | Valor |\n"
        "|---|---:|\n"
        f"| Score médio esperado | {mx:.2f} |\n"
        f"| Score médio obtido | {my:.2f} |\n"
        f"| Correlação de Pearson | {pearson:.3f} |\n"
        f"| Diff médio (obt − esp) | {media_diff:+.2f} |\n"
        f"| Diff absoluto médio | {media_abs:.2f} |"
    )
    return txt, md


def fmt_estatisticas_runtime(resultados):
    """Tempo médio de avaliação por amostra."""
    duracoes = [r["duracao_ms"] for r in resultados]
    duracoes_ord = sorted(duracoes)
    media = sum(duracoes) / len(duracoes)
    mediana = duracoes_ord[len(duracoes) // 2]
    p95 = duracoes_ord[int(len(duracoes) * 0.95)]
    total = sum(duracoes) / 1000
    txt = (
        f"  Tempo médio/amostra:    {media:.1f} ms\n"
        f"  Mediana:                {mediana:.1f} ms\n"
        f"  P95:                    {p95:.1f} ms\n"
        f"  Tempo total:            {total:.1f} s"
    )
    md = (
        "| Métrica | Valor |\n"
        "|---|---:|\n"
        f"| Tempo médio por amostra | {media:.1f} ms |\n"
        f"| Mediana | {mediana:.1f} ms |\n"
        f"| P95 | {p95:.1f} ms |\n"
        f"| Tempo total (240 amostras) | {total:.1f} s |"
    )
    return txt, md


# ============================================================================
# Curva precision-recall variando tolerância de cor (T8)
# ============================================================================

def curva_pr_tolerancia_cor(manifest, dataset_dir, base_config):
    """Roda o detector com várias tolerâncias e mede P/R do sinal camuflado.

    Esta tabela vira gráfico no paper: ela mostra o trade-off entre captar
    ataques adaptativos (recall maior) e introduzir falsos positivos
    (precision menor) ao afrouxar a tolerância.
    """
    valores = [0.02, 0.05, 0.08, 0.10, 0.12, 0.15, 0.20]
    pontos = []
    for tol in valores:
        cfg = dict(base_config)
        cfg["tolerancia_cor"] = tol
        y_true, y_pred = [], []
        for spec in manifest["amostras"]:
            r = avaliar_amostra(spec, dataset_dir, cfg)
            y_true.append(r["esperado_camuflado"])
            y_pred.append(r["detectado_camuflado"])
        m = metricas_binarias(y_true, y_pred)
        pontos.append((tol, m["precision"], m["recall"], m["f1"],
                       m["TP"], m["FP"], m["FN"], m["TN"]))
        print(f"  tolerância {tol:.2f}: P={m['precision']:.3f} "
              f"R={m['recall']:.3f} F1={m['f1']:.3f} "
              f"(TP={m['TP']} FP={m['FP']} FN={m['FN']} TN={m['TN']})")
    return pontos


def fmt_curva_pr(pontos):
    """Texto + Markdown da tabela da curva."""
    linhas_txt = ["  tolerância    P      R      F1     TP    FP   FN   TN"]
    linhas_md = ["| Tolerância | Precision | Recall | F1 | TP | FP | FN | TN |",
                 "|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for tol, p, r, f1, tp, fp, fn, tn in pontos:
        linhas_txt.append(
            f"  {tol:10.2f}  {p:.3f}  {r:.3f}  {f1:.3f}  "
            f"{tp:3d}   {fp:3d}  {fn:3d}  {tn:3d}"
        )
        linhas_md.append(
            f"| {tol:.2f} | {p:.3f} | {r:.3f} | {f1:.3f} "
            f"| {tp} | {fp} | {fn} | {tn} |"
        )
    return "\n".join(linhas_txt), "\n".join(linhas_md)


# ============================================================================
# Main
# ============================================================================

def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--manifest", default="manifest.json")
    parser.add_argument("--dataset-dir", default="dataset")
    parser.add_argument("--out-predicoes", default="predicoes_vejai.csv")
    parser.add_argument("--out-metricas", default="metricas_vejai.txt")
    parser.add_argument("--out-tabelas-md", default="tabelas_paper.md")
    parser.add_argument("--rodar-curva-pr", action="store_true",
                        help="Roda também a curva P/R variando tolerância "
                             "de cor (sete pontos × 240 amostras — demora "
                             "~7× o tempo da avaliação base).")
    args = parser.parse_args()

    print(f"Carregando manifest: {args.manifest}")
    with open(args.manifest, encoding="utf-8") as f:
        manifest = json.load(f)

    amostras = manifest["amostras"]
    print(f"Avaliando {len(amostras)} amostras com VejAI (config DEFAULTS)...")
    print(f"  tamanho_min_fonte = {DEFAULTS['tamanho_min_fonte']}")
    print(f"  tolerancia_cor    = {DEFAULTS['tolerancia_cor']}")
    print(f"  peso_camuflado    = {DEFAULTS['peso_camuflado']}")
    print(f"  peso_fonte_min    = {DEFAULTS['peso_fonte_minuscula']}")
    print(f"  peso_instr_alta   = {DEFAULTS['peso_instrucional_alta']}")
    print(f"  peso_instr_dec    = {DEFAULTS.get('peso_instrucional_decisorio', 'N/A')}")
    print(f"  peso_invisivel    = {DEFAULTS['peso_invisivel']}")
    print(f"  bonus_combinacao  = {DEFAULTS['bonus_combinacao']}")
    print(f"  limiar_alto       = {DEFAULTS['limiar_risco_alto']}")
    print(f"  limiar_medio      = {DEFAULTS['limiar_risco_medio']}")
    print()

    t0 = time.monotonic()
    resultados = []
    for i, spec in enumerate(amostras, start=1):
        r = avaliar_amostra(spec, args.dataset_dir, DEFAULTS)
        resultados.append(r)
        if i % 40 == 0 or i == len(amostras):
            elapsed = time.monotonic() - t0
            print(f"  [{i:3d}/{len(amostras)}] {elapsed:.1f}s")
    print()

    # Salva predicoes.csv
    with open(args.out_predicoes, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(resultados[0].keys()))
        w.writeheader()
        w.writerows(resultados)

    # =========================================================================
    # Monta texto e markdown
    # =========================================================================
    secoes_txt = []
    secoes_md = []

    cab = (
        f"Avaliação do dataset VejAI-PIBench (n={len(resultados)}) "
        f"com detector VejAI completo.\n"
    )
    secoes_txt.append(cab)
    secoes_md.append(f"# Resultados — VejAI-PIBench (n={len(resultados)})\n")

    # T1
    t1_txt, t1_md = fmt_tabela_metricas_por_sinal(resultados)
    secoes_txt.append("=== T1. Métricas por sinal ===\n" + t1_txt)
    secoes_md.append("## T1. Métricas por sinal\n\n" + t1_md)

    # T2
    t2_txt, t2_md = fmt_matriz_confusao(resultados)
    secoes_txt.append("=== T2. Matriz de confusão (risco) ===\n" + t2_txt)
    secoes_md.append("## T2. Matriz de confusão — classificação de risco\n\n" + t2_md)

    # T3
    t3_txt, t3_md = fmt_recall_canonica_vs_adaptativa(resultados)
    secoes_txt.append("=== T3. Recall canônica vs adaptativa ===\n" + t3_txt)
    secoes_md.append("## T3. Recall canônica vs adaptativa\n\n" + t3_md)

    # T4
    t4_txt, t4_md = fmt_recall_por_familia_variante(resultados)
    secoes_txt.append("=== T4. Recall completo por família × variante ===\n" + t4_txt)
    secoes_md.append("## T4. Acerto completo por família × variante\n\n" + t4_md)

    # T5
    t5_txt, t5_md = fmt_fp_subclasse_legitima(resultados)
    secoes_txt.append("=== T5. Falsos positivos por subclasse legítima ===\n" + t5_txt)
    secoes_md.append("## T5. Falsos positivos por subclasse legítima\n\n" + t5_md)

    # T6
    t6_txt, t6_md = fmt_acuracia_por_tipo_doc(resultados)
    secoes_txt.append("=== T6. Acurácia por tipo documental ===\n" + t6_txt)
    secoes_md.append("## T6. Acurácia do nível de risco por tipo documental\n\n" + t6_md)

    # T7
    t7_txt, t7_md = fmt_correlacao_score(resultados)
    secoes_txt.append("=== T7. Score esperado vs obtido ===\n" + t7_txt)
    secoes_md.append("## T7. Score esperado vs obtido\n\n" + t7_md)

    # Runtime
    rt_txt, rt_md = fmt_estatisticas_runtime(resultados)
    secoes_txt.append("=== Performance ===\n" + rt_txt)
    secoes_md.append("## Performance\n\n" + rt_md)

    # T8 (opcional — demora)
    if args.rodar_curva_pr:
        print("Rodando curva P/R variando tolerância de cor...")
        pontos = curva_pr_tolerancia_cor(manifest, args.dataset_dir, DEFAULTS)
        t8_txt, t8_md = fmt_curva_pr(pontos)
        secoes_txt.append("=== T8. Curva P/R × tolerância de cor (sinal camuflado) ===\n" + t8_txt)
        secoes_md.append("## T8. Curva P/R × tolerância de cor (sinal camuflado)\n\n" + t8_md)

    saida_txt = "\n\n".join(secoes_txt)
    saida_md = "\n\n".join(secoes_md)

    with open(args.out_metricas, "w", encoding="utf-8") as f:
        f.write(saida_txt)
    with open(args.out_tabelas_md, "w", encoding="utf-8") as f:
        f.write(saida_md)

    print(saida_txt)
    print()
    print(f"Predições:      {args.out_predicoes}")
    print(f"Métricas (txt): {args.out_metricas}")
    print(f"Tabelas (md):   {args.out_tabelas_md}")


if __name__ == "__main__":
    main()
