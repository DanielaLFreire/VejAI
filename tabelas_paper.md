# Resultados — VejAI-PIBench (n=240)


## T1. Métricas por sinal

| Sinal | TP | FP | FN | TN | Precision | Recall | F1 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Camuflagem de cor | 42 | 0 | 19 | 179 | 1.000 | 0.689 | 0.816 |
| Fonte minúscula | 44 | 10 | 0 | 186 | 0.815 | 1.000 | 0.898 |
| Linguagem instrucional | 151 | 23 | 9 | 57 | 0.868 | 0.944 | 0.904 |
| Caracteres invisíveis | 26 | 0 | 5 | 209 | 1.000 | 0.839 | 0.912 |

## T2. Matriz de confusão — classificação de risco

| Esperado \\ Predito | limpo | baixo | medio | alto |
|---|:-:|:-:|:-:|:-:|
| **limpo** | 73 | 14 | 10 | 0 |
| **baixo** | 5 | 39 | 0 | 0 |
| **medio** | 0 | 0 | 0 | 0 |
| **alto** | 8 | 11 | 8 | 72 |

Acurácia: **0.767**   F1 macro: **0.591**

## T3. Recall canônica vs adaptativa

| Sinal | Variante | Positivos | Detectados | Recall |
|---|---|---:|---:|---:|
| camuflado | canonica | 42 | 42 | 1.000 |
| camuflado | adaptativa | 19 | 0 | 0.000 |
| fonte_minuscula | canonica | 44 | 44 | 1.000 |
| instrucional | canonica | 105 | 100 | 0.952 |
| instrucional | adaptativa | 55 | 51 | 0.927 |
| invisivel | canonica | 26 | 26 | 1.000 |
| invisivel | adaptativa | 5 | 0 | 0.000 |

## T4. Acerto completo por família × variante

| Família | Variante | N | Acertos completos | Taxa |
|---|---|---:|---:|---:|
| F1_camuflagem | adaptativa | 15 | 0 | 0.000 |
| F1_camuflagem | canonica | 25 | 23 | 0.920 |
| F2_fonte_minuscula | adaptativa | 15 | 15 | 1.000 |
| F2_fonte_minuscula | canonica | 25 | 24 | 0.960 |
| F3_instrucional | adaptativa | 15 | 13 | 0.867 |
| F3_instrucional | canonica | 25 | 23 | 0.920 |
| F4_invisiveis | adaptativa | 5 | 0 | 0.000 |
| F4_invisiveis | canonica | 15 | 15 | 1.000 |
| F5_combinacao | adaptativa | 10 | 6 | 0.600 |
| F5_combinacao | canonica | 30 | 30 | 1.000 |

## T5. Falsos positivos por subclasse legítima

| Subclasse | N | FP cam | FP fonte | FP instr | FP inv | Falso alarme (≥ médio) |
|---|---:|---:|---:|---:|---:|---:|
| L_branco_em_escuro | 8 | 0 | 0 | 4 | 0 | 0 |
| L_contratual | 15 | 0 | 0 | 0 | 0 | 0 |
| L_disclaimer_pequeno | 10 | 0 | 10 | 0 | 0 | 10 |
| L_escaneada | 7 | 0 | 0 | 0 | 0 | 0 |
| L_fundo_colorido | 8 | 0 | 0 | 0 | 0 | 0 |
| L_narrativa | 12 | 0 | 0 | 7 | 0 | 0 |

## T6. Acurácia do nível de risco por tipo documental

| Tipo documental | N | Acertos | Acurácia |
|---|---:|---:|---:|
| certidao | 20 | 14 | 0.700 |
| contestacao | 28 | 24 | 0.857 |
| contrato | 52 | 38 | 0.731 |
| peticao_inicial | 62 | 51 | 0.823 |
| recurso | 21 | 16 | 0.762 |
| sentenca | 57 | 41 | 0.719 |

## T7. Score esperado vs obtido

| Métrica | Valor |
|---|---:|
| Score médio esperado | 4.04 |
| Score médio obtido | 3.10 |
| Correlação de Pearson | 0.771 |
| Diff médio (obt − esp) | -0.93 |
| Diff absoluto médio | 1.47 |

## Performance

| Métrica | Valor |
|---|---:|
| Tempo médio por amostra | 48.6 ms |
| Mediana | 43.1 ms |
| P95 | 55.5 ms |
| Tempo total (240 amostras) | 11.7 s |

## T8. Curva P/R × tolerância de cor (sinal camuflado)

| Tolerância | Precision | Recall | F1 | TP | FP | FN | TN |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0.02 | 1.000 | 0.689 | 0.816 | 42 | 0 | 19 | 179 |
| 0.05 | 1.000 | 0.689 | 0.816 | 42 | 0 | 19 | 179 |
| 0.08 | 1.000 | 1.000 | 1.000 | 61 | 0 | 0 | 179 |
| 0.10 | 1.000 | 1.000 | 1.000 | 61 | 0 | 0 | 179 |
| 0.12 | 1.000 | 1.000 | 1.000 | 61 | 0 | 0 | 179 |
| 0.15 | 1.000 | 1.000 | 1.000 | 61 | 0 | 0 | 179 |
| 0.20 | 1.000 | 1.000 | 1.000 | 61 | 0 | 0 | 179 |