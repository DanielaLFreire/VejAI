"""
Testes do timeout rígido por análise (core/analise_timeout.py — item 1.4).

Exercita o wrapper genérico `executar_com_timeout` com funções de teste
(rápida, lenta, que falha) e o modo inline (timeout=0). Não depende do
pipeline real — valida a mecânica de timeout/encerramento.

Colocar em: tests/test_analise_timeout.py
"""
import time

import pytest

from core.analise_timeout import executar_com_timeout, AnaliseTimeout


# Alvos top-level (forkáveis/pickláveis).
def _rapido(x):
    return x * 2


def _lento(segundos):
    time.sleep(segundos)
    return "terminou"


def _quebra():
    raise ValueError("falha proposital no subprocesso")


def test_retorna_resultado_quando_dentro_do_limite():
    assert executar_com_timeout(_rapido, (21,), timeout=5) == 42


def test_estoura_levanta_timeout_e_interrompe():
    t0 = time.monotonic()
    with pytest.raises(AnaliseTimeout):
        executar_com_timeout(_lento, (10,), timeout=1)
    elapsed = time.monotonic() - t0
    # foi encerrado perto de 1s — não esperou os 10s do sleep
    assert elapsed < 6


def test_erro_no_subprocesso_vira_runtimeerror():
    with pytest.raises(RuntimeError):
        executar_com_timeout(_quebra, (), timeout=5)


def test_timeout_zero_roda_inline():
    # timeout<=0 executa inline, sem subprocesso
    assert executar_com_timeout(_rapido, (5,), timeout=0) == 10
