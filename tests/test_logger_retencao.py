"""
Testa a retenção/expurgo de logs (achado 1.10 — relatório STI 4).

`expurgar_logs_antigos()` remove os arquivos `vejai-AAAA-MM-DD.jsonl` cuja
data (extraída do NOME do arquivo, não do mtime) seja anterior ao período de
retenção, preservando os recentes. Casos cobertos:
  - remove antigos e mantém recentes (incluindo o limite exato);
  - retenção 0 = infinita (não remove nada);
  - nomes fora do padrão são ignorados (não quebram o expurgo);
  - diretório inexistente não levanta exceção.

Colocar em: tests/test_logger_retencao.py
"""
from datetime import datetime, timezone, timedelta

import pytest

import core.logger as logger


def _criar_jsonl(dir_logs, data):
    """Cria um vejai-AAAA-MM-DD.jsonl com a data dada no nome."""
    arq = dir_logs / f"vejai-{data:%Y-%m-%d}.jsonl"
    arq.write_text('{"acao":"teste"}\n', encoding="utf-8")
    return arq


@pytest.fixture
def dir_logs_tmp(tmp_path, monkeypatch):
    """Aponta DIR_LOGS do logger para um diretório temporário isolado."""
    d = tmp_path / "logs"
    d.mkdir()
    monkeypatch.setattr(logger, "DIR_LOGS", d)
    return d


def test_remove_antigos_preserva_recentes(dir_logs_tmp):
    hoje = datetime.now(timezone.utc).date()
    recente      = _criar_jsonl(dir_logs_tmp, hoje - timedelta(days=5))
    no_limite    = _criar_jsonl(dir_logs_tmp, hoje - timedelta(days=29))
    antigo       = _criar_jsonl(dir_logs_tmp, hoje - timedelta(days=40))
    muito_antigo = _criar_jsonl(dir_logs_tmp, hoje - timedelta(days=400))

    logger.expurgar_logs_antigos(dias_retencao=30)

    assert recente.exists()
    assert no_limite.exists()        # 29 dias < 30 → mantém
    assert not antigo.exists()       # 40 dias → remove
    assert not muito_antigo.exists()


def test_retencao_zero_mantem_tudo(dir_logs_tmp):
    hoje = datetime.now(timezone.utc).date()
    antigo = _criar_jsonl(dir_logs_tmp, hoje - timedelta(days=500))

    logger.expurgar_logs_antigos(dias_retencao=0)   # 0 = retenção infinita

    assert antigo.exists()


def test_ignora_nomes_fora_do_padrao(dir_logs_tmp):
    healthz = dir_logs_tmp / "healthz.json"
    healthz.write_text("{}", encoding="utf-8")
    sem_data = dir_logs_tmp / "vejai-backup.jsonl"   # casa o glob, data inválida
    sem_data.write_text("{}", encoding="utf-8")

    logger.expurgar_logs_antigos(dias_retencao=1)

    assert healthz.exists()    # não casa o padrão vejai-*.jsonl
    assert sem_data.exists()   # data não-parseável → ignorado, não removido


def test_diretorio_inexistente_nao_quebra(tmp_path, monkeypatch):
    monkeypatch.setattr(logger, "DIR_LOGS", tmp_path / "nao_existe")
    # Não deve levantar exceção mesmo sem o diretório.
    logger.expurgar_logs_antigos(dias_retencao=30)
