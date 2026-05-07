#!/usr/bin/env bash
#
# Roda os testes do VejAI e salva a saída em arquivo de texto com
# cabeçalho de auditoria (data, ambiente, versão). Útil para anexar
# a relatórios de implantação e protocolos institucionais.
#
# Uso:
#   ./gerar_relatorio_testes.sh
#
# Saída:
#   relatorios/relatorio-testes-AAAA-MM-DD-HHMM.txt

# Cria pasta de relatórios se não existir
mkdir -p relatorios

DATA=$(date +'%Y-%m-%d-%H%M')
ARQUIVO="relatorios/relatorio-testes-${DATA}.txt"

# Cabeçalho de auditoria
{
    echo "=========================================================================="
    echo "VejAI -- Relatorio de execucao de testes automatizados"
    echo "=========================================================================="
    echo
    echo "Data/hora:        $(date '+%d/%m/%Y %H:%M:%S %Z')"
    echo "Servidor:         $(hostname 2>/dev/null || echo 'desconhecido')"
    echo "Usuario:          $(whoami 2>/dev/null || echo 'desconhecido')"
    echo "Diretorio:        $(pwd)"
    echo "Versao Python:    $(python --version 2>&1 || python3 --version 2>&1)"
    echo "Versao pytest:    $(pytest --version 2>&1 | head -1)"
    if command -v git >/dev/null 2>&1 && [ -d .git ]; then
        echo "Commit Git:       $(git rev-parse --short HEAD 2>/dev/null || echo 'N/A')"
        echo "Branch:           $(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo 'N/A')"
    fi
    echo
    echo "=========================================================================="
    echo "EXECUCAO DOS TESTES"
    echo "=========================================================================="
    echo
} > "$ARQUIVO"

# Roda pytest e anexa saída.
# --color=no evita códigos ANSI (cores) no arquivo texto.
pytest --color=no >> "$ARQUIVO" 2>&1
EXIT_CODE=$?

# Resultado final
{
    echo
    echo "=========================================================================="
    if [ $EXIT_CODE -eq 0 ]; then
        echo "RESULTADO FINAL: TODOS OS TESTES PASSARAM"
    else
        echo "RESULTADO FINAL: FALHA -- codigo de saida $EXIT_CODE"
    fi
    echo "=========================================================================="
} >> "$ARQUIVO"

# Feedback no terminal
echo "Relatorio gerado: $ARQUIVO"
echo "Total de linhas:  $(wc -l < "$ARQUIVO")"
if [ $EXIT_CODE -eq 0 ]; then
    echo "Resultado:        OK -- todos os testes passaram"
else
    echo "Resultado:        FALHA (codigo $EXIT_CODE)"
fi

exit $EXIT_CODE
