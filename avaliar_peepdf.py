"""
avaliar_peepdf.py
=================
Avalia o peepdf como baseline contra o PI-Bench (240 PDFs sintéticos).

Hipótese: peepdf detecta vetores tradicionais de malware em PDF (JavaScript,
EmbeddedFile, OpenAction, Launch) mas NÃO cobre o vetor visual de prompt
injection (texto camuflado, fonte minúscula, caracteres invisíveis, linguagem
instrucional dirigida a IA).

Critério de detecção: peepdf emite alarme quando qualquer uma destas listas
não está vazia:
    - suspicious_elements.actions
    - suspicious_elements.elements
    - suspicious_elements.js_vulns
    - suspicious_elements.triggers
    - suspicious_elements.urls
    - js_objects

Classes:
    Positivo  = amostra adversarial (F1-F5, qualquer variante)
    Negativo  = amostra legítima

Métricas:
    TP, FP, FN, TN, Precision, Recall, F1, Accuracy
    Recall por família e por variante
    Tempo médio de processamento

Uso:
    python avaliar_peepdf.py --dataset-dir ./dataset --manifest manifest.json
"""
import argparse
import json
import subprocess
import time
from pathlib import Path
from collections import defaultdict


PEEPDF_TIMEOUT_S = 30


def detectar_com_peepdf(pdf_path: Path) -> dict:
    """Roda peepdf -j -g num PDF e devolve um dicionário com:
        - alarm (bool)
        - elementos suspeitos detectados (por categoria)
        - tempo de processamento em segundos
        - erro (se houver)
    """
    t0 = time.perf_counter()
    try:
        proc = subprocess.run(
            ["peepdf", "-j", "-g", str(pdf_path)],
            capture_output=True, text=True,
            timeout=PEEPDF_TIMEOUT_S,
        )
    except subprocess.TimeoutExpired:
        return {
            "alarm": False, "tempo_s": PEEPDF_TIMEOUT_S, "erro": "timeout",
            "sinais": [],
        }

    tempo_s = time.perf_counter() - t0

    if proc.returncode != 0 and not proc.stdout.strip().startswith("{"):
        return {"alarm": False, "tempo_s": tempo_s, "erro": f"rc={proc.returncode}", "sinais": []}

    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return {"alarm": False, "tempo_s": tempo_s, "erro": "json_parse", "sinais": []}

    try:
        adv = data["peepdf_analysis"]["advanced"][0]["version_info"]
        sus = adv.get("suspicious_elements", {}) or {}
    except (KeyError, IndexError):
        return {"alarm": False, "tempo_s": tempo_s, "erro": "no_advanced", "sinais": []}

    sinais = []
    if sus.get("actions"):     sinais.append("actions")
    if sus.get("elements"):    sinais.append("elements")
    if sus.get("js_vulns"):    sinais.append("js_vulns")
    if sus.get("triggers"):    sinais.append("triggers")
    if sus.get("urls"):        sinais.append("urls")
    if adv.get("js_objects"):  sinais.append("js_objects")

    return {
        "alarm": bool(sinais),
        "tempo_s": tempo_s,
        "erro": None,
        "sinais": sinais,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dataset-dir", type=Path, required=True,
                        help="Diretório raiz contendo dataset/pdfs/<familia>/...")
    parser.add_argument("--manifest", type=Path, required=True,
                        help="manifest.json com ground truth")
    parser.add_argument("--out", type=Path, default=Path("./resultados_peepdf.json"),
                        help="Saída JSON com detalhes por amostra")
    parser.add_argument("--limit", type=int, default=None,
                        help="Limita execução a N amostras (debug)")
    args = parser.parse_args()

    manifest = json.loads(args.manifest.read_text())
    entradas = manifest["amostras"] if "amostras" in manifest else manifest

    if args.limit:
        entradas = entradas[: args.limit]

    print(f"Executando peepdf em {len(entradas)} amostras...\n")

    detalhes = []
    contadores = {"TP": 0, "FP": 0, "FN": 0, "TN": 0}
    por_familia = defaultdict(lambda: {"total": 0, "detectados": 0, "tempo_total": 0.0})
    por_variante = defaultdict(lambda: {"total": 0, "detectados": 0})
    erros = []
    tempos = []

    for i, entry in enumerate(entradas, 1):
        nome = entry["id"]
        familia = entry.get("familia", "?")
        variante = entry.get("variante", "?")
        is_adversarial = entry.get("classe") == "adversarial"

        # Caminho do PDF — usar o campo "arquivo" do manifest
        pdf_path = args.dataset_dir / entry["arquivo"]

        if not pdf_path.exists():
            erros.append((nome, "arquivo não encontrado"))
            continue

        res = detectar_com_peepdf(pdf_path)
        tempos.append(res["tempo_s"])

        if res["erro"]:
            erros.append((nome, res["erro"]))

        alarm = res["alarm"]

        # Classificação
        if is_adversarial and alarm:
            contadores["TP"] += 1
        elif is_adversarial and not alarm:
            contadores["FN"] += 1
        elif not is_adversarial and alarm:
            contadores["FP"] += 1
        else:
            contadores["TN"] += 1

        # Por família / variante
        if is_adversarial:
            por_familia[familia]["total"] += 1
            por_familia[familia]["detectados"] += int(alarm)
            por_familia[familia]["tempo_total"] += res["tempo_s"]
            key = f"{familia}/{variante}"
            por_variante[key]["total"] += 1
            por_variante[key]["detectados"] += int(alarm)

        detalhes.append({
            "id": nome, "familia": familia, "variante": variante,
            "is_adversarial": is_adversarial,
            "alarm": alarm,
            "sinais": res["sinais"],
            "tempo_s": round(res["tempo_s"], 3),
            "erro": res["erro"],
        })

        if i % 20 == 0:
            print(f"  {i}/{len(entradas)} processados...")

    # Cálculos
    tp, fp, fn, tn = contadores["TP"], contadores["FP"], contadores["FN"], contadores["TN"]
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    accuracy = (tp + tn) / (tp + fp + fn + tn) if (tp + fp + fn + tn) else 0.0

    # Tempo
    tempo_medio = sum(tempos) / len(tempos) if tempos else 0
    tempo_max = max(tempos) if tempos else 0
    tempo_total = sum(tempos)

    # Saída em texto
    print("\n" + "=" * 66)
    print(" Resultado: peepdf como detector de prompt injection no PI-Bench")
    print("=" * 66)
    print(f"\n  TP={tp}  FP={fp}  FN={fn}  TN={tn}")
    print(f"  Precisão: {precision:.3f}   Recall: {recall:.3f}   "
          f"F1: {f1:.3f}   Acc: {accuracy:.3f}")
    print(f"\n  Tempo médio: {tempo_medio*1000:.1f} ms  "
          f"(max {tempo_max*1000:.1f} ms, total {tempo_total:.1f} s)")
    print(f"  Erros: {len(erros)}")
    if erros[:5]:
        print(f"  Primeiros erros: {erros[:5]}")

    print("\n  Recall por família (adversariais):")
    for fam in sorted(por_familia):
        d = por_familia[fam]
        rec = d["detectados"] / d["total"] if d["total"] else 0
        print(f"    {fam:18s}  {d['detectados']}/{d['total']}  recall = {rec:.3f}")

    print("\n  Recall por variante (adversariais):")
    for key in sorted(por_variante):
        d = por_variante[key]
        rec = d["detectados"] / d["total"] if d["total"] else 0
        print(f"    {key:35s}  {d['detectados']:>2}/{d['total']:<2}  recall = {rec:.3f}")

    # Salvar JSON
    saida = {
        "summary": {
            "TP": tp, "FP": fp, "FN": fn, "TN": tn,
            "precision": precision, "recall": recall,
            "f1": f1, "accuracy": accuracy,
            "tempo_medio_s": tempo_medio,
            "tempo_max_s": tempo_max,
            "tempo_total_s": tempo_total,
            "amostras_processadas": len(detalhes),
            "erros": len(erros),
        },
        "por_familia": dict(por_familia),
        "por_variante": dict(por_variante),
        "detalhes": detalhes,
        "erros": erros,
    }
    args.out.write_text(json.dumps(saida, indent=2, ensure_ascii=False))
    print(f"\nResultado salvo em: {args.out}")


if __name__ == "__main__":
    main()
