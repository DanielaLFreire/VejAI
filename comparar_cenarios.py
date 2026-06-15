"""
Orquestrador da avaliação comparativa baseline × corrigido (PI-Bench).

Roda o avaliador PI-Bench sobre os MESMOS 240 PDFs em dois cenários que
diferem apenas em dois parâmetros (ver configs_avaliacao.py):

    BASELINE  : tolerancia_cor=0.05, chars_invisiveis=135 cp  (detector do paper)
    CORRIGIDO : tolerancia_cor=0.08, chars_invisiveis=396 cp  (correção)

NÃO reimplementa métricas: reutiliza avaliar_amostra() e as funções fmt_*
do próprio avaliar_dataset_vejai.py, garantindo que a metodologia é idêntica
à que gerou as tabelas atuais do paper. A única coisa que varia entre as
duas rodadas é a config.

Saídas (em --out-dir, default ./comparacao):
    predicoes_baseline.csv   predicoes_corrigido.csv   — por amostra, cada cenário
    comparacao.txt           comparacao.md             — todas as tabelas, lado a lado

Uso (a partir da raiz do repositório VejAI):
    python comparar_cenarios.py --manifest manifest.json --dataset-dir dataset
    python comparar_cenarios.py --rodar-curva-pr        # inclui T8 (config-indep.)
"""

import argparse
import csv
import json
import time
from pathlib import Path

# Reutiliza TUDO do avaliador oficial (mesma metodologia, mesmas tabelas).
import avaliar_dataset_vejai as av
from configs_avaliacao import CONFIG_BASELINE, CONFIG_CORRIGIDO


# ---------------------------------------------------------------------------
# Execução de um cenário
# ---------------------------------------------------------------------------

def rodar_cenario(nome, config, amostras, dataset_dir):
    """Roda avaliar_amostra (do avaliador oficial) sobre todas as amostras."""
    print(f"\n=== Cenário {nome} "
          f"(τ={config['tolerancia_cor']}, "
          f"chars=<{len(config['chars_invisiveis'])} cp>) ===")
    resultados = []
    t0 = time.monotonic()
    for i, spec in enumerate(amostras, start=1):
        resultados.append(av.avaliar_amostra(spec, dataset_dir, config))
        if i % 40 == 0 or i == len(amostras):
            print(f"  [{nome}] [{i:3d}/{len(amostras)}] "
                  f"{time.monotonic() - t0:.1f}s")
    return resultados


def salvar_predicoes(resultados, caminho):
    with open(caminho, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(resultados[0].keys()))
        w.writeheader()
        w.writerows(resultados)


# ---------------------------------------------------------------------------
# Δ-resumo — espelha exatamente a filtragem do T3 (adaptativa) e do T5 (FP)
# ---------------------------------------------------------------------------

# Getters idênticos aos usados em fmt_recall_canonica_vs_adaptativa (T3).
_SINAIS_T3 = [
    ("camuflado",
        lambda r: r["esperado_camuflado"],
        lambda r: r["detectado_camuflado"]),
    ("invisivel",
        lambda r: r["esperado_invisivel"],
        lambda r: r["detectado_invisivel"]),
]


def _recall_variante(resultados, variante, get_true, get_pred):
    pos = [r for r in resultados if r["variante"] == variante and get_true(r)]
    det = sum(1 for r in pos if get_pred(r))
    rec = det / len(pos) if pos else None
    return det, len(pos), rec


def _fp_legitimas(resultados):
    """Falsos alarmes (risco >= médio) nas amostras legítimas — lógica do T5."""
    leg = [r for r in resultados if r["classe"] == "legitima"]
    fa = sum(1 for r in leg if r["risco_obtido"] in ("medio", "alto"))
    return fa, len(leg)


def fmt_delta(rb, rc):
    """Monta o Δ-resumo (txt, md) comparando os três números-chave."""
    linhas_txt = ["Δ-RESUMO (baseline → corrigido)"]
    linhas_md = [
        "| Métrica | Baseline | Corrigido | Δ |",
        "|---|---:|---:|---:|",
    ]

    def _linha(rotulo, db, nb, recb, dc, nc, recc):
        sb = f"{db}/{nb}" + (f" = {recb:.3f}" if recb is not None else " (n/a)")
        sc = f"{dc}/{nc}" + (f" = {recc:.3f}" if recc is not None else " (n/a)")
        delta = (f"{(recc - recb):+.3f}"
                 if (recb is not None and recc is not None) else "—")
        linhas_txt.append(f"  {rotulo:34s} {sb:>16s}  →  {sc:>16s}   ({delta})")
        linhas_md.append(f"| {rotulo} | {sb} | {sc} | {delta} |")

    for chave, get_true, get_pred in _SINAIS_T3:
        for variante in ("adaptativa",):  # o foco da correção
            db, nb, recb = _recall_variante(rb, variante, get_true, get_pred)
            dc, nc, recc = _recall_variante(rc, variante, get_true, get_pred)
            _linha(f"recall {chave} ({variante})",
                   db, nb, recb, dc, nc, recc)

    # Teste de segurança do τ=0.08: FP nas legítimas não pode subir.
    fab, nlb = _fp_legitimas(rb)
    fac, nlc = _fp_legitimas(rc)
    linhas_txt.append(
        f"  {'falsos alarmes legítimas (≥médio)':34s} "
        f"{fab}/{nlb:<14d}  →  {fac}/{nlc:<14d}   ({fac - fab:+d})"
    )
    linhas_md.append(
        f"| falsos alarmes legítimas (≥médio) | {fab}/{nlb} "
        f"| {fac}/{nlc} | {fac - fab:+d} |"
    )

    if fac > fab:
        aviso = ("  ATENÇÃO: τ=0.08 AUMENTOU falsos alarmes em legítimas "
                 f"(+{fac - fab}). Revisar T5 antes de adotar.")
        linhas_txt.append(aviso)
        linhas_md.append(f"\n> **{aviso.strip()}**")

    return "\n".join(linhas_txt), "\n".join(linhas_md)


# ---------------------------------------------------------------------------
# Emissão das tabelas lado a lado
# ---------------------------------------------------------------------------

# Tabelas produzidas pelo avaliador que queremos comparar (rótulo, função).
_TABELAS = [
    ("T1. Métricas por sinal",            av.fmt_tabela_metricas_por_sinal),
    ("T2. Matriz de confusão (risco)",    av.fmt_matriz_confusao),
    ("T3. Recall canônica vs adaptativa", av.fmt_recall_canonica_vs_adaptativa),
    ("T4. Recall por família × variante", av.fmt_recall_por_familia_variante),
    ("T5. FP por subclasse legítima",     av.fmt_fp_subclasse_legitima),
    ("T6. Acurácia por tipo documental",  av.fmt_acuracia_por_tipo_doc),
    ("T7. Score esperado vs obtido",      av.fmt_correlacao_score),
    ("Performance (runtime)",             av.fmt_estatisticas_runtime),
]


def montar_saidas(rb, rc, manifest, dataset_dir, rodar_curva_pr):
    secoes_txt, secoes_md = [], []

    cab = (f"Comparação PI-Bench — baseline (τ=0.05, 135cp) × "
           f"corrigido (τ=0.08, 396cp). n={len(rb)} por cenário.")
    secoes_txt.append(cab)
    secoes_md.append(f"# Comparação PI-Bench: baseline × corrigido\n\n{cab}\n")

    # Δ-resumo no topo
    d_txt, d_md = fmt_delta(rb, rc)
    secoes_txt.append("=== " + d_txt)
    secoes_md.append("## Δ-resumo\n\n" + d_md)

    # Cada tabela: bloco baseline + bloco corrigido
    for rotulo, fn in _TABELAS:
        b_txt, b_md = fn(rb)
        c_txt, c_md = fn(rc)
        secoes_txt.append(
            f"=== {rotulo} ===\n"
            f"--- [BASELINE  τ=0.05 | 135cp] ---\n{b_txt}\n"
            f"--- [CORRIGIDO τ=0.08 | 396cp] ---\n{c_txt}"
        )
        secoes_md.append(
            f"## {rotulo}\n\n"
            f"**Baseline (τ=0.05 | 135cp)**\n\n{b_md}\n\n"
            f"**Corrigido (τ=0.08 | 396cp)**\n\n{c_md}"
        )

    # T8 (curva de tolerância): independe da config — roda uma vez só.
    if rodar_curva_pr:
        print("\nRodando curva P/R × tolerância (compartilhada entre cenários)...")
        pontos = av.curva_pr_tolerancia_cor(manifest, dataset_dir, CONFIG_CORRIGIDO)
        t8_txt, t8_md = av.fmt_curva_pr(pontos)
        secoes_txt.append(
            "=== T8. Curva P/R × tolerância (compartilhada) ===\n" + t8_txt)
        secoes_md.append(
            "## T8. Curva P/R × tolerância (compartilhada)\n\n" + t8_md)

    return "\n\n".join(secoes_txt), "\n\n".join(secoes_md)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--manifest", default="manifest.json")
    parser.add_argument("--dataset-dir", default="dataset")
    parser.add_argument("--out-dir", default="comparacao")
    parser.add_argument("--rodar-curva-pr", action="store_true",
                        help="Inclui a curva P/R × tolerância (T8). "
                             "Roda uma vez (config-independente).")
    args = parser.parse_args()

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    print(f"Carregando manifest: {args.manifest}")
    with open(args.manifest, encoding="utf-8") as f:
        manifest = json.load(f)
    amostras = manifest["amostras"]
    print(f"{len(amostras)} amostras. Rodando os dois cenários "
          f"sobre os MESMOS PDFs...")

    rb = rodar_cenario("BASELINE", CONFIG_BASELINE, amostras, args.dataset_dir)
    rc = rodar_cenario("CORRIGIDO", CONFIG_CORRIGIDO, amostras, args.dataset_dir)

    salvar_predicoes(rb, out / "predicoes_baseline.csv")
    salvar_predicoes(rc, out / "predicoes_corrigido.csv")

    saida_txt, saida_md = montar_saidas(
        rb, rc, manifest, args.dataset_dir, args.rodar_curva_pr)

    (out / "comparacao.txt").write_text(saida_txt, encoding="utf-8")
    (out / "comparacao.md").write_text(saida_md, encoding="utf-8")

    print("\n" + saida_txt)
    print(f"\nPredições baseline : {out / 'predicoes_baseline.csv'}")
    print(f"Predições corrigido: {out / 'predicoes_corrigido.csv'}")
    print(f"Comparação (txt)   : {out / 'comparacao.txt'}")
    print(f"Comparação (md)    : {out / 'comparacao.md'}")


if __name__ == "__main__":
    main()
