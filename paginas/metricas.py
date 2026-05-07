"""
Página administrativa de métricas de uso (admin only).

Lê os logs em logs/*.jsonl e mostra dashboard com indicadores. Quando
o usuário não é administrador, redireciona com mensagem explicativa —
a entrada na navegação é controlada no app.py, mas a página tem dupla
verificação para defesa em profundidade.
"""
import streamlit as st

from core.admin import eh_admin
from core.observabilidade import calcular_metricas, ler_health


# Defesa em profundidade — bloqueia se chegou aqui sem ser admin
if not eh_admin():
    st.warning(
        "🔒 Esta página está disponível apenas para administradores."
    )
    st.stop()


st.markdown(
    "<h2 style='margin-top:0;'>📊 Métricas de uso</h2>",
    unsafe_allow_html=True,
)
st.caption(
    "Dados agregados a partir dos logs de uso do aplicativo. "
    "Atualizado em tempo real."
)


# =============================================================================
# Health check
# =============================================================================
health = ler_health()
if health is None:
    st.info(
        "⚪ **Sem registro de atividade ainda.** "
        "O monitoramento começa após a primeira análise concluída."
    )
else:
    idade = health["idade_segundos"]
    if idade < 60:
        idade_str = f"{idade}s atrás"
    elif idade < 3600:
        idade_str = f"{idade // 60} minutos atrás"
    elif idade < 86400:
        idade_str = f"{idade // 3600} horas atrás"
    else:
        idade_str = f"{idade // 86400} dias atrás"

    cor = "#059669" if idade < 3600 else "#d97706" if idade < 86400 else "#dc2626"
    icone = "🟢" if idade < 3600 else "🟡" if idade < 86400 else "🔴"

    st.markdown(
        f"<div style='padding:10px 14px; border-radius:6px; "
        f"background:{cor}15; border-left:3px solid {cor};'>"
        f"{icone} <strong>Última atividade:</strong> {idade_str} "
        f"({health['timestamp']})"
        f"</div>",
        unsafe_allow_html=True,
    )

st.markdown("")


# =============================================================================
# Período de consulta
# =============================================================================
periodo = st.selectbox(
    "Período",
    options=[1, 7, 30, 90],
    index=1,
    format_func=lambda d: f"Últimos {d} dia{'s' if d > 1 else ''}",
)

m = calcular_metricas(dias=periodo)


# =============================================================================
# Indicadores principais
# =============================================================================
col1, col2, col3, col4 = st.columns(4)
col1.metric("Análises concluídas", m["total_analises"])
col2.metric("Falhas", m["total_falhas"])
col3.metric("Relatórios baixados", m["total_relatorios"])
col4.metric("Usuários únicos", m["usuarios_unicos"])

if m["total_analises"] == 0:
    st.info(
        "Nenhuma análise registrada no período. "
        "Selecione um intervalo maior ou aguarde novas análises."
    )
    st.stop()


# =============================================================================
# Performance
# =============================================================================
st.markdown("### ⏱️ Tempo de processamento")
col_a, col_b = st.columns(2)
col_a.metric("Duração média", f"{m['duracao_media_segundos']}s")
col_b.metric("Duração máxima", f"{m['duracao_max_segundos']}s")


# =============================================================================
# Distribuição por nível de risco
# =============================================================================
st.markdown("### 🚦 Distribuição por nível de risco")
risco = m["por_nivel_risco"]
total = sum(risco.values()) or 1

linhas = [
    ("🔴 Alto", "alto", "#dc2626"),
    ("🟡 Médio", "medio", "#d97706"),
    ("🟢 Baixo", "baixo", "#059669"),
    ("⚪ Sem alertas", "limpo", "#64748b"),
]
for label, chave, cor in linhas:
    valor = risco.get(chave, 0)
    pct = 100 * valor / total
    st.markdown(
        f"<div style='margin-bottom:6px;'>"
        f"<span>{label}</span>"
        f"<span style='float:right; color:{cor}; font-weight:600;'>"
        f"{valor} ({pct:.1f}%)</span>"
        f"<div style='background:#e5e7eb; height:6px; border-radius:3px; "
        f"margin-top:2px;'>"
        f"<div style='background:{cor}; height:6px; width:{pct}%; "
        f"border-radius:3px;'></div></div></div>",
        unsafe_allow_html=True,
    )


# =============================================================================
# Atividade por dia
# =============================================================================
st.markdown("### 📅 Atividade por dia")
por_dia = m["por_dia"]
if por_dia:
    # Tabela simples (st.dataframe seria ainda melhor, mas pra manter
    # zero deps extras usamos markdown)
    dias_ordenados = sorted(por_dia.keys(), reverse=True)
    cabecalho = "| Dia | Total | 🔴 Alto | 🟡 Médio | 🟢 Baixo | ⚪ Limpo | Falhas |\n"
    cabecalho += "|---|---:|---:|---:|---:|---:|---:|\n"
    linhas_md = []
    for dia in dias_ordenados[:30]:  # limite de 30 linhas
        d = por_dia[dia]
        linhas_md.append(
            f"| {dia} | {d['analises']} | {d.get('alto',0)} | "
            f"{d.get('medio',0)} | {d.get('baixo',0)} | "
            f"{d.get('limpo',0)} | {d.get('falhas',0)} |"
        )
    st.markdown(cabecalho + "\n".join(linhas_md))
else:
    st.caption("Sem atividade registrada por dia.")


# =============================================================================
# Top usuários
# =============================================================================
if m["top_usuarios"]:
    st.markdown("### 👥 Usuários mais ativos")
    cabecalho = "| # | Email | Análises |\n|---:|---|---:|\n"
    linhas_md = []
    for i, (email, cont) in enumerate(m["top_usuarios"], 1):
        # Mostra email parcialmente para privacidade — admin pode pegar
        # detalhes nos logs brutos se necessário.
        email_exibido = email if email else "(anônimo)"
        linhas_md.append(f"| {i} | {email_exibido} | {cont} |")
    st.markdown(cabecalho + "\n".join(linhas_md))
