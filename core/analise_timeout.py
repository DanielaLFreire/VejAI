"""
Timeout rígido por análise (item 1.4 da revisão de segurança STI 4).

`analisar_pdf` roda em um subprocesso; se exceder o tempo limite, o processo
é encerrado e a análise falha de forma controlada (AnaliseTimeout). Isso
protege o servidor contra PDFs grandes, malformados ou construídos para
consumir CPU/memória indefinidamente — um scan travado não derruba nem
congela a aplicação.

Como subproduto, rodar em subprocesso isola a análise: a memória usada é
liberada ao encerrar o processo. Limites rígidos de CPU/memória por cgroup
(o "worker isolado" do relatório) continuam sendo responsabilidade da
infraestrutura — este módulo entrega a parte que depende da aplicação.

Notas:
  - Start method `fork` (padrão no Linux): o filho herda o estado do pai,
    incluindo o modelo spaCy já carregado. Use `prewarm_analise()` no boot
    para garantir que o modelo esteja quente no pai (ver app.py).
  - O resultado (lista de achados — dicts puros) trafega por uma Queue; é
    pequeno e picklável. Lemos da fila ANTES de dar join, evitando o
    deadlock clássico de fork+Queue.
  - TIMEOUT_ANALISE_SEGUNDOS = 0 desliga o timeout (roda inline). Não
    recomendado em produção.
"""

import logging
import multiprocessing as mp
import queue as _queue

from core.config import TIMEOUT_ANALISE_SEGUNDOS
from core.pipeline import analisar_pdf

_log = logging.getLogger("vejai.timeout")


class AnaliseTimeout(Exception):
    """Levantada quando a análise excede o tempo limite e é interrompida."""


def _worker(func, args, q):
    """Executa func(*args) no subprocesso e devolve o resultado pela fila."""
    try:
        q.put(("ok", func(*args)))
    except Exception as e:  # pragma: no cover - caminho de erro do filho
        q.put(("erro", repr(e)))


def executar_com_timeout(func, args=(), timeout=None):
    """
    Roda `func(*args)` em subprocesso com tempo limite (segundos).

    Retorna o resultado de func. Levanta AnaliseTimeout no estouro, ou
    RuntimeError se func falhar dentro do subprocesso. Com timeout <= 0,
    executa inline (sem subprocesso).
    """
    timeout = TIMEOUT_ANALISE_SEGUNDOS if timeout is None else timeout
    if timeout <= 0:
        return func(*args)

    ctx = mp.get_context("fork")
    q = ctx.Queue()
    p = ctx.Process(target=_worker, args=(func, args, q), daemon=True)
    p.start()
    try:
        try:
            status, payload = q.get(timeout=timeout)
        except _queue.Empty:
            _log.warning("análise excedeu %ss; encerrando subprocesso", timeout)
            p.terminate()
            p.join(timeout=5)
            if p.is_alive():           # não respeitou SIGTERM → SIGKILL
                p.kill()
                p.join(timeout=5)
            raise AnaliseTimeout(
                f"A análise excedeu o tempo limite de {timeout}s e foi "
                f"interrompida."
            )
    finally:
        if p.is_alive():
            p.join(timeout=1)

    if status == "erro":
        raise RuntimeError(payload)
    return payload


def analisar_pdf_com_timeout(pdf_bytes, config, timeout=None):
    """Como pipeline.analisar_pdf, mas com timeout rígido em subprocesso."""
    return executar_com_timeout(analisar_pdf, (pdf_bytes, config), timeout)


def prewarm_analise():
    """
    Pré-aquece o pipeline no PROCESSO-PAI (carrega o spaCy uma vez), para que
    os subprocessos forkados herdem o modelo já carregado e não recarreguem a
    cada análise. Roda uma análise trivial sobre um PDF em branco em memória.

    Silencioso: falha de pre-warm não pode impedir o boot do app.
    """
    try:
        import fitz
        doc = fitz.open()
        doc.new_page(width=200, height=200)
        pdf_bytes = doc.tobytes()
        doc.close()
        from core.config import DEFAULTS
        analisar_pdf(pdf_bytes, DEFAULTS)
    except Exception:
        _log.exception("falha no pre-warm da análise (ignorada)")
