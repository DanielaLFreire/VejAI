"""Testes de health check e métricas (core/observabilidade.py)."""
import json
import shutil
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pytest

from core import observabilidade


@pytest.fixture
def tmp_logs(tmp_path, monkeypatch):
    """Redireciona DIR_LOGS para um tmp para testes isolados."""
    monkeypatch.setattr(observabilidade, "DIR_LOGS", tmp_path)
    monkeypatch.setattr(
        observabilidade,
        "ARQ_HEALTH",
        tmp_path / "healthz.json",
    )
    return tmp_path


def _evento(acao, usuario_email="user@x", **extras):
    """Helper: cria dict de evento como o logger gravaria."""
    base = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "acao": acao,
        "usuario_email": usuario_email,
    }
    base.update(extras)
    return base


def _gravar_eventos(tmp_logs, dia, eventos):
    """Grava lista de eventos no arquivo do dia (formato JSON Lines)."""
    arq = tmp_logs / f"vejai-{dia}.jsonl"
    with arq.open("w", encoding="utf-8") as f:
        for ev in eventos:
            f.write(json.dumps(ev) + "\n")


class TestHealthCheck:
    def test_ler_health_inexistente(self, tmp_logs):
        assert observabilidade.ler_health() is None

    def test_atualizar_e_ler_health(self, tmp_logs):
        observabilidade.atualizar_health("ok")
        h = observabilidade.ler_health()
        assert h is not None
        assert h["status"] == "ok"
        assert "timestamp" in h
        assert h["idade_segundos"] >= 0
        assert h["idade_segundos"] < 5  # acabou de gravar

    def test_atualizar_health_idempotente(self, tmp_logs):
        """Múltiplas chamadas só sobrescrevem o arquivo, sem erro."""
        observabilidade.atualizar_health("ok")
        observabilidade.atualizar_health("ok")
        observabilidade.atualizar_health("degraded")
        h = observabilidade.ler_health()
        assert h["status"] == "degraded"


class TestMetricas:
    def test_diretorio_inexistente_metricas_vazias(self, tmp_path, monkeypatch):
        # Aponta para diretório que não existe
        monkeypatch.setattr(observabilidade, "DIR_LOGS", tmp_path / "nope")
        m = observabilidade.calcular_metricas()
        assert m["total_analises"] == 0
        assert m["usuarios_unicos"] == 0

    def test_conta_analises_concluidas(self, tmp_logs):
        hoje = datetime.now(timezone.utc).date().strftime("%Y-%m-%d")
        eventos = [
            _evento("analise_concluida", nivel_risco="alto", duracao_segundos=2.0),
            _evento("analise_concluida", nivel_risco="medio", duracao_segundos=1.5),
            _evento("analise_concluida", nivel_risco="limpo", duracao_segundos=3.0),
        ]
        _gravar_eventos(tmp_logs, hoje, eventos)

        m = observabilidade.calcular_metricas()
        assert m["total_analises"] == 3
        assert m["por_nivel_risco"]["alto"] == 1
        assert m["por_nivel_risco"]["medio"] == 1
        assert m["por_nivel_risco"]["limpo"] == 1

    def test_conta_falhas(self, tmp_logs):
        hoje = datetime.now(timezone.utc).date().strftime("%Y-%m-%d")
        eventos = [
            _evento("analise_concluida", nivel_risco="baixo", duracao_segundos=1.0),
            _evento("analise_falhou", erro="x"),
            _evento("analise_falhou", erro="y"),
        ]
        _gravar_eventos(tmp_logs, hoje, eventos)

        m = observabilidade.calcular_metricas()
        assert m["total_analises"] == 1
        assert m["total_falhas"] == 2

    def test_conta_relatorios(self, tmp_logs):
        hoje = datetime.now(timezone.utc).date().strftime("%Y-%m-%d")
        eventos = [
            _evento("relatorio_baixado"),
            _evento("relatorio_baixado"),
        ]
        _gravar_eventos(tmp_logs, hoje, eventos)

        m = observabilidade.calcular_metricas()
        assert m["total_relatorios"] == 2

    def test_usuarios_unicos(self, tmp_logs):
        hoje = datetime.now(timezone.utc).date().strftime("%Y-%m-%d")
        eventos = [
            _evento("analise_concluida", usuario_email="alice@x",
                    nivel_risco="alto", duracao_segundos=1.0),
            _evento("analise_concluida", usuario_email="alice@x",
                    nivel_risco="alto", duracao_segundos=1.0),
            _evento("analise_concluida", usuario_email="bob@x",
                    nivel_risco="medio", duracao_segundos=1.0),
        ]
        _gravar_eventos(tmp_logs, hoje, eventos)

        m = observabilidade.calcular_metricas()
        assert m["usuarios_unicos"] == 2
        # Alice aparece 2x no top
        emails = dict(m["top_usuarios"])
        assert emails["alice@x"] == 2
        assert emails["bob@x"] == 1

    def test_duracao_media_e_max(self, tmp_logs):
        hoje = datetime.now(timezone.utc).date().strftime("%Y-%m-%d")
        eventos = [
            _evento("analise_concluida", nivel_risco="alto", duracao_segundos=1.0),
            _evento("analise_concluida", nivel_risco="alto", duracao_segundos=2.0),
            _evento("analise_concluida", nivel_risco="alto", duracao_segundos=3.0),
        ]
        _gravar_eventos(tmp_logs, hoje, eventos)

        m = observabilidade.calcular_metricas()
        assert m["duracao_media_segundos"] == 2.0
        assert m["duracao_max_segundos"] == 3.0

    def test_linha_corrompida_ignorada(self, tmp_logs):
        """Linhas mal-formadas no JSONL não devem quebrar a análise."""
        hoje = datetime.now(timezone.utc).date().strftime("%Y-%m-%d")
        arq = tmp_logs / f"vejai-{hoje}.jsonl"
        bom = json.dumps(
            _evento("analise_concluida", nivel_risco="alto", duracao_segundos=1.0)
        )
        with arq.open("w", encoding="utf-8") as f:
            f.write(bom + "\n")
            f.write("isto nao eh json\n")    # linha corrompida
            f.write(bom + "\n")
            f.write("\n")                     # linha vazia

        m = observabilidade.calcular_metricas()
        # As 2 linhas válidas são contadas, as corrompidas ignoradas
        assert m["total_analises"] == 2

    def test_filtra_por_periodo(self, tmp_logs):
        """Logs fora da janela de N dias não devem ser contados."""
        hoje = datetime.now(timezone.utc).date()
        ontem = (hoje - timedelta(days=1)).strftime("%Y-%m-%d")
        muito_antigo = (hoje - timedelta(days=20)).strftime("%Y-%m-%d")

        _gravar_eventos(tmp_logs, ontem, [
            _evento("analise_concluida", nivel_risco="alto", duracao_segundos=1.0),
        ])
        _gravar_eventos(tmp_logs, muito_antigo, [
            _evento("analise_concluida", nivel_risco="alto", duracao_segundos=1.0),
        ])

        m = observabilidade.calcular_metricas(dias=7)
        # Só o de ontem entra; o de 20 dias atrás é ignorado
        assert m["total_analises"] == 1
