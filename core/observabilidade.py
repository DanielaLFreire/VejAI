"""
Health check e métricas agregadas a partir dos logs JSON Lines.

Health check:
  Mantém arquivo `logs/healthz.json` com timestamp da última execução
  bem-sucedida. Uma sonda externa (cron, monitor institucional do TJSP)
  pode ler este arquivo e disparar alerta se o timestamp ficar muito
  antigo — sinal de que o servidor parou.

Métricas:
  Lê os arquivos `logs/vejai-AAAA-MM-DD.jsonl` e calcula contadores
  agregados sobre uma janela de tempo. Pensado para a equipe de operação
  consultar via página administrativa, não para BI complexo (esse fica
  com ferramentas externas que ingerem o JSONL).

Princípios:
  - Tudo silencioso em caso de erro (igual ao logger): falha de
    observabilidade não pode quebrar o app.
  - Read-only sobre os logs — não escreve neles, não os corrompe.
  - Cacheado quando faz sentido (st.cache_data) para não reler arquivos
    a cada interação na página de métricas.
"""
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

from core.config import DIR_BASE


DIR_LOGS = DIR_BASE / "logs"
ARQ_HEALTH = DIR_LOGS / "healthz.json"


# =============================================================================
# Health check
# =============================================================================

def atualizar_health(status="ok"):
    """
    Atualiza o arquivo de health check. Chamado após cada análise
    bem-sucedida e em outros pontos importantes do app.

    O conteúdo é JSON simples: timestamp + status. Uma sonda externa lê
    e compara o timestamp com o tempo atual — se estiver mais que N
    minutos defasado, dispara alerta.
    """
    try:
        DIR_LOGS.mkdir(parents=True, exist_ok=True)
        payload = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "status": status,
        }
        ARQ_HEALTH.write_text(json.dumps(payload), encoding="utf-8")
    except Exception:
        # Falha silenciosa
        pass


def ler_health():
    """
    Lê o último estado de saúde registrado.

    Retorna dict com `timestamp`, `status` e `idade_segundos`, ou None
    se o arquivo não existe (app nunca rodou ou logs/ inacessível).
    """
    try:
        if not ARQ_HEALTH.exists():
            return None
        dados = json.loads(ARQ_HEALTH.read_text(encoding="utf-8"))
        ts = datetime.fromisoformat(dados["timestamp"])
        idade = (datetime.now(timezone.utc) - ts).total_seconds()
        dados["idade_segundos"] = int(idade)
        return dados
    except Exception:
        return None


# =============================================================================
# Métricas agregadas dos logs
# =============================================================================

def _ler_eventos(dias=7):
    """
    Lê eventos dos últimos N dias dos arquivos diários.

    Iterador para evitar carregar tudo na memória — em deployments
    longos os logs podem ficar grandes.
    """
    if not DIR_LOGS.exists():
        return

    hoje = datetime.now(timezone.utc).date()
    datas = [hoje - timedelta(days=i) for i in range(dias)]

    for d in datas:
        arq = DIR_LOGS / f"vejai-{d.strftime('%Y-%m-%d')}.jsonl"
        if not arq.exists():
            continue
        try:
            with arq.open("r", encoding="utf-8") as f:
                for linha in f:
                    linha = linha.strip()
                    if not linha:
                        continue
                    try:
                        yield json.loads(linha)
                    except json.JSONDecodeError:
                        # Linha corrompida — ignora
                        continue
        except OSError:
            # Arquivo inacessível — ignora
            continue


def calcular_metricas(dias=7):
    """
    Devolve dict com métricas agregadas dos últimos N dias.

    Estrutura do retorno:
        {
            "periodo_dias": 7,
            "total_analises": 145,
            "total_falhas": 3,
            "total_relatorios": 32,
            "usuarios_unicos": 12,
            "por_nivel_risco": {"alto": 22, "medio": 41, "baixo": 35, "limpo": 47},
            "duracao_media_segundos": 2.34,
            "duracao_max_segundos": 8.91,
            "por_dia": {"2026-05-06": {"analises": 23, "alto": 4, ...}, ...},
            "top_usuarios": [(email, contagem), ...],  # 10 mais ativos
        }
    """
    metricas = {
        "periodo_dias": dias,
        "total_analises": 0,
        "total_falhas": 0,
        "total_relatorios": 0,
        "usuarios_unicos": set(),
        "por_nivel_risco": Counter(),
        "duracao_media_segundos": 0.0,
        "duracao_max_segundos": 0.0,
        "por_dia": defaultdict(lambda: {
            "analises": 0,
            "alto": 0, "medio": 0, "baixo": 0, "limpo": 0,
            "falhas": 0,
        }),
        "top_usuarios": [],
    }

    duracoes = []
    contagem_usuarios = Counter()

    for evento in _ler_eventos(dias=dias):
        acao = evento.get("acao")
        ts = evento.get("timestamp", "")
        dia_str = ts[:10] if ts else "indefinido"

        email = evento.get("usuario_email", "")
        if email:
            metricas["usuarios_unicos"].add(email)

        if acao == "analise_concluida":
            metricas["total_analises"] += 1
            contagem_usuarios[email] += 1

            nivel = evento.get("nivel_risco", "indefinido")
            metricas["por_nivel_risco"][nivel] += 1
            metricas["por_dia"][dia_str]["analises"] += 1
            if nivel in ("alto", "medio", "baixo", "limpo"):
                metricas["por_dia"][dia_str][nivel] += 1

            duracao = evento.get("duracao_segundos")
            if duracao is not None:
                duracoes.append(duracao)

        elif acao == "analise_falhou":
            metricas["total_falhas"] += 1
            metricas["por_dia"][dia_str]["falhas"] += 1

        elif acao == "relatorio_baixado":
            metricas["total_relatorios"] += 1

    # Pós-processamento
    metricas["usuarios_unicos"] = len(metricas["usuarios_unicos"])
    if duracoes:
        metricas["duracao_media_segundos"] = round(sum(duracoes) / len(duracoes), 2)
        metricas["duracao_max_segundos"] = round(max(duracoes), 2)
    metricas["por_nivel_risco"] = dict(metricas["por_nivel_risco"])
    metricas["por_dia"] = dict(metricas["por_dia"])
    metricas["top_usuarios"] = contagem_usuarios.most_common(10)

    return metricas
