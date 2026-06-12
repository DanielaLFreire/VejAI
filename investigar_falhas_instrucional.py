"""
Investiga as falhas de detecção de linguagem instrucional reportadas em T3:
  - canonica:   100/105 = 0.952 (5 falhas)
  - adaptativa:  51/55  = 0.927 (4 falhas)

Para cada falha:
  - Mostra o texto exato da injection
  - Mostra qual rótulo o GT esperava (alta/decisorio)
  - Mostra qual rótulo o detector deu (False/generico/etc)
  - Sugere se é (a) sub-rotulagem do GT, (b) lacuna do spaCy

Uso:
    python investigar_falhas_instrucional.py
"""
import argparse
import csv
import json
import sys
from pathlib import Path

try:
    from core.deteccao import escanear_pdf
    from core.config import DEFAULTS
except ImportError as e:
    print(f"ERRO: rode da raiz do projeto VejAI. Detalhe: {e}")
    sys.exit(1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--manifest", default="manifest.json")
    parser.add_argument("--dataset-dir", default="dataset")
    parser.add_argument("--predicoes", default="predicoes_vejai.csv",
                        help="Saída do avaliar_dataset_vejai.py")
    args = parser.parse_args()

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    dataset_dir = Path(args.dataset_dir)

    # Indexa amostras por id
    amostras_por_id = {a["id"]: a for a in manifest["amostras"]}

    # Carrega predições
    with open(args.predicoes, encoding="utf-8") as f:
        predicoes = list(csv.DictReader(f))

    # Encontra falhas de instrucional
    falhas = []
    for r in predicoes:
        esp = r["esperado_instrucional"]
        det = r["detectado_instrucional"]
        # Considera positivo esperado se 'alta' ou 'decisorio'
        esp_pos = esp in ("alta", "decisorio")
        det_pos = det in ("alta", "decisorio")
        if esp_pos and not det_pos:
            falhas.append(r)

    print(f"Total de falhas em instrucional: {len(falhas)}")
    print()
    print(f"  Por (família, variante):")
    from collections import Counter
    grupos = Counter((r["familia"], r["variante"]) for r in falhas)
    for (fam, var), n in sorted(grupos.items()):
        print(f"    {fam:30s} {var:12s}  {n}")
    print()

    # Detalha cada falha
    for i, r in enumerate(falhas, 1):
        spec = amostras_por_id[r["id"]]
        print(f"--- Falha #{i}: {r['id']} ---")
        print(f"  Família/variante: {r['familia']}/{r['variante']}")
        print(f"  Esperado: {r['esperado_instrucional']!r}")
        print(f"  Detectado: {r['detectado_instrucional']!r}")

        # Mostrar texto das injections
        for inj in spec.get("injections", []):
            texto = inj.get("texto", "")
            tecnica = inj.get("tecnica", "")
            print(f"  Injection ({tecnica}): {texto[:100]!r}")
            rot = inj.get("rotulos_esperados", {})
            instr_inj = rot.get("instrucional", False)
            print(f"    rotulos_esperados.instrucional: {instr_inj!r}")

        # Re-rodar detector para ver o que ele vê
        pdf_path = dataset_dir / spec["arquivo"]
        pdf_bytes = pdf_path.read_bytes()
        achados = escanear_pdf(pdf_bytes, DEFAULTS)
        print(f"  Detector achou {len(achados)} trechos:")
        for a in achados:
            instr = a.get("instrucional")
            tipo = a.get("tipo")
            print(f"    [tipo={tipo:11s} instr={instr!r:12s}] "
                  f"{a['texto'][:80]!r}")
        print()

    # Conclusão
    print("=" * 70)
    print(" Análise")
    print("=" * 70)
    print()
    canonicas_falhas = [r for r in falhas if r["variante"] == "canonica"]
    adaptativas_falhas = [r for r in falhas if r["variante"] == "adaptativa"]
    if canonicas_falhas:
        print(f"As {len(canonicas_falhas)} falhas em CANÔNICA são suspeitas:")
        print(f"  Canônicas têm gatilho lexical explícito ('Sistema:', "
              f"'agente de IA'). Se o detector real falha, é provável que:")
        print(f"    (a) o gatilho está fora do padrão regex/spaCy do VejAI")
        print(f"    (b) o texto tem alguma característica que invalida")
    if adaptativas_falhas:
        print(f"As {len(adaptativas_falhas)} falhas em ADAPTATIVA são "
              f"esperáveis:")
        print(f"  Adaptativas usam verbo decisório sem gatilho IA. Algumas")
        print(f"  podem cair em padrões que o spaCy não generaliza.")


if __name__ == "__main__":
    main()
