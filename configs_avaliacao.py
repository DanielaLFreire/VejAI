"""
Configurações para a avaliação comparativa baseline × corrigido (PI-Bench).

Os dois cenários derivam do dicionário de produção (`core.config.DEFAULTS`)
e sobrescrevem APENAS dois parâmetros — os únicos sob estudo:

    1. tolerancia_cor   : 0.05 (baseline) → 0.08 (corrigido)
    2. chars_invisiveis : CHARS_INVISIVEIS_BASE (135 cp) → conjunto completo (396 cp)

Todo o restante (pesos, limiares, tamanho mínimo de fonte) é herdado de
DEFAULTS e mantido idêntico nos dois cenários. Esse congelamento é o
controle do experimento: qualquer diferença observada nas tabelas (T1, T3,
T5, baselines) é causalmente atribuível às duas mudanças acima, e a nada
mais.

Uso esperado pelo orquestrador (passo 3):

    from configs_avaliacao import CONFIG_BASELINE, CONFIG_CORRIGIDO

Auto-verificação (rodar a partir da raiz do repositório):

    python configs_avaliacao.py
"""

from core.config import DEFAULTS
from core.deteccao import CHARS_INVISIVEIS_BASE, CHARS_INVISIVEIS


# Cenário A — reproduz o detector histórico avaliado no paper.
#   tolerancia_cor = 0.05  → não captura camuflagem com diff RGB > 0.05
#   chars_invisiveis = 135 → não captura variation selectors / CGJ / math ops
CONFIG_BASELINE = {
    **DEFAULTS,
    "tolerancia_cor": 0.05,
    "chars_invisiveis": CHARS_INVISIVEIS_BASE,
}

# Cenário B — detector corrigido (estado de produção atual).
#   tolerancia_cor = 0.08  → captura os 19 ataques F1 adaptativos
#   chars_invisiveis = 396 → captura os 5 ataques F4 adaptativos
CONFIG_CORRIGIDO = {
    **DEFAULTS,
    "tolerancia_cor": 0.08,
    "chars_invisiveis": CHARS_INVISIVEIS,
}


# As duas chaves que, por desenho, podem diferir entre os cenários.
CHAVES_SOB_ESTUDO = ("tolerancia_cor", "chars_invisiveis")


def diferencas(a, b):
    """Retorna {chave: (valor_a, valor_b)} para chaves com valores distintos."""
    chaves = set(a) | set(b)
    return {
        k: (a.get(k), b.get(k))
        for k in chaves
        if a.get(k) != b.get(k)
    }


def _resumo_chars(v):
    """Descreve um conjunto de chars de forma compacta para impressão."""
    if isinstance(v, (set, frozenset)):
        return f"<{len(v)} code points>"
    return repr(v)


if __name__ == "__main__":
    diff = diferencas(CONFIG_BASELINE, CONFIG_CORRIGIDO)

    print("Diferenças entre CONFIG_BASELINE e CONFIG_CORRIGIDO:")
    for k, (va, vb) in sorted(diff.items()):
        if k == "chars_invisiveis":
            va, vb = _resumo_chars(va), _resumo_chars(vb)
        print(f"  - {k}: baseline={va}  corrigido={vb}")

    # Controle: as ÚNICAS diferenças permitidas são as duas chaves sob estudo.
    inesperadas = set(diff) - set(CHAVES_SOB_ESTUDO)
    if inesperadas:
        raise SystemExit(
            f"ERRO DE CONTROLE: as configs diferem em chaves não previstas: "
            f"{sorted(inesperadas)}. O experimento não está controlado."
        )

    print(
        f"\nOK — as configs diferem em exatamente {len(diff)} chave(s), "
        f"todas sob estudo: {sorted(diff)}."
    )
    print(f"  baseline : tolerancia_cor={CONFIG_BASELINE['tolerancia_cor']}, "
          f"chars={_resumo_chars(CONFIG_BASELINE['chars_invisiveis'])}")
    print(f"  corrigido: tolerancia_cor={CONFIG_CORRIGIDO['tolerancia_cor']}, "
          f"chars={_resumo_chars(CONFIG_CORRIGIDO['chars_invisiveis'])}")
