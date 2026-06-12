#!/bin/bash
# Roda a avaliação do dataset VejAI-PIBench contra o detector real do VejAI
# e salva a saída em relatorios/ com cabeçalho de auditoria.
#
# Pré-requisitos:
#   - manifest.json no diretório raiz do projeto
#   - dataset/ no diretório raiz do projeto (com pdfs/ e hashes.txt)
#   - avaliar_dataset_vejai.py no diretório raiz do projeto
#   - venv do VejAI ativo OU rodando do .venv/bin/python
#
# Uso:
#   ./gerar_relatorio_avaliacao.sh                # avaliação base
#   ./gerar_relatorio_avaliacao.sh --rodar-curva-pr   # inclui curva P/R (~7x mais demorado)

set -euo pipefail

# Diretório raiz = onde está o script
DIR_RAIZ="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR_RAIZ"

# Garantir saída
mkdir -p relatorios

TIMESTAMP="$(date +%Y-%m-%d-%H%M)"
ARQUIVO="relatorios/relatorio-avaliacao-${TIMESTAMP}.txt"

# Argumentos extras passados ao avaliador
EXTRA_ARGS="$*"

# Resolve Python: preferir venv local
if [[ -x ".venv/bin/python" ]]; then
    PYTHON=".venv/bin/python"
else
    PYTHON="$(command -v python || command -v python3)"
fi

# Coletar metadados de auditoria
PY_VERSION="$($PYTHON --version 2>&1)"
PYMUPDF_VERSION="$($PYTHON -c 'import fitz; print(fitz.__version__)' 2>/dev/null || echo 'não instalado')"
SPACY_VERSION="$($PYTHON -c 'import spacy; print(spacy.__version__)' 2>/dev/null || echo 'não instalado')"
SPACY_MODEL_OK="$($PYTHON -c 'import spacy; spacy.load("pt_core_news_sm"); print("pt_core_news_sm carregado")' 2>/dev/null || echo 'NÃO disponível (usando fallback regex)')"
GIT_COMMIT="$(git rev-parse HEAD 2>/dev/null || echo 'não é repo git')"
GIT_BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo 'desconhecido')"

# Total de PDFs esperado e contagem real
TOTAL_PDFS="$(find dataset/pdfs -name '*.pdf' 2>/dev/null | wc -l | tr -d ' ')"

# Cabeçalho de auditoria
{
    echo "============================================================"
    echo " VejAI — Avaliação do dataset VejAI-PIBench"
    echo "============================================================"
    echo " Data/hora:        $(date '+%Y-%m-%d %H:%M:%S %z')"
    echo " Servidor:         $(hostname)"
    echo " Usuário:          $(whoami)"
    echo " Diretório:        $(pwd)"
    echo "------------------------------------------------------------"
    echo " Python:           $PY_VERSION"
    echo " PyMuPDF:          $PYMUPDF_VERSION"
    echo " spaCy:            $SPACY_VERSION"
    echo " Modelo PT:        $SPACY_MODEL_OK"
    echo "------------------------------------------------------------"
    echo " Git branch:       $GIT_BRANCH"
    echo " Git commit:       $GIT_COMMIT"
    echo "------------------------------------------------------------"
    echo " Dataset:          dataset/pdfs/"
    echo " PDFs encontrados: $TOTAL_PDFS"
    echo " Manifest:         manifest.json"
    echo " Argumentos extras: ${EXTRA_ARGS:-(nenhum)}"
    echo "============================================================"
    echo
} | tee "$ARQUIVO"

# Sanity check: dataset existe?
if [[ "$TOTAL_PDFS" -eq 0 ]]; then
    echo "ERRO: nenhum PDF encontrado em dataset/pdfs/" | tee -a "$ARQUIVO"
    echo "Execute primeiro:  python gerar_dataset.py --out-dir dataset" | tee -a "$ARQUIVO"
    exit 1
fi

# Executa a avaliação. As saídas (predições, métricas, tabelas-md)
# vão para a raiz; só o relatório com cabeçalho fica em relatorios/.
{
    echo "Iniciando avaliação..."
    echo
    $PYTHON avaliar_dataset_vejai.py $EXTRA_ARGS 2>&1
    echo
    echo "============================================================"
    echo " Avaliação concluída em: $(date '+%Y-%m-%d %H:%M:%S %z')"
    echo "============================================================"
    echo
    echo "Saídas geradas:"
    echo "  predicoes_vejai.csv   — uma linha por amostra"
    echo "  metricas_vejai.txt    — todas as tabelas em texto"
    echo "  tabelas_paper.md      — todas as tabelas em Markdown"
    echo
    echo "Relatório completo desta execução: $ARQUIVO"
} | tee -a "$ARQUIVO"

echo
echo "Pronto. Resumo desta execução em: $ARQUIVO"
