"""
Autenticação OAuth2/OIDC (Azure AD) e utilidades relacionadas.

Fluxo authorization-code com validação de state, nonce e aud:
  1. ENABLE_AUTH=false (permitido apenas em DESENVOLVIMENTO) -> visitante.
  2. Sessão já tem token -> valida claims (iss, aud, nonce) e devolve.
  3. URL com ?code= -> callback do Azure: valida state, troca code por token.
  4. Caso contrário -> tela de login (gera e guarda state+nonce), interrompe.

Notas de segurança:
  - state e nonce são gerados por tentativa de login, guardados em
    st.session_state (escopo de usuário) e validados no retorno -- proteção
    contra login-CSRF (state) e replay/confusão de token (nonce). aud é
    validado contra o client_id.
  - A OAuth2Session NÃO é cacheada globalmente: apenas metadados públicos e
    JWKS (que praticamente não mudam) são cacheados. Uma instância nova é
    criada por execução, de modo que estado/callback/tokens nunca são
    compartilhados entre sessões de usuários distintos.
  - Em ambientes que não sejam DESENVOLVIMENTO, a autenticação é
    obrigatória: se ENABLE_AUTH estiver desligado ou a configuração estiver
    ausente/incorreta, o acesso falha fechado (st.stop), nunca abre anônimo.
  - Exceções vão para o log do servidor (logger "vejai.auth"); a tela mostra
    apenas mensagem amigável, sem detalhes técnicos.
"""

import base64
import logging
import secrets as _secrets
from pathlib import Path

import streamlit as st

from core.config import ENABLE_AUTH, APP_ENVIRONMENT, LOGO_PATH

_log = logging.getLogger("vejai.auth")

# Ambientes em que a autenticação é obrigatória (falha fechada).
_AMBIENTES_PROTEGIDOS = {"PRODUÇÃO", "PRODUCAO", "HOMOLOGAÇÃO", "HOMOLOGACAO"}


@st.cache_data
def carregar_logo_b64(logo_path):
    """Carrega a logo em base64 para embutir em HTML inline."""
    p = Path(logo_path)
    if not p.exists():
        return None
    with open(p, "rb") as f:
        return base64.b64encode(f.read()).decode()


@st.cache_resource
def _carregar_metadata_jwks():
    """
    Busca e cacheia APENAS dados públicos do tenant: metadados OIDC e JWKS.

    Cacheado porque praticamente não mudam e têm TTL longo. NÃO inclui a
    OAuth2Session -- esta é criada por execução (ver _criar_cliente_oauth)
    para não compartilhar estado/tokens entre sessões de usuários.

    Retorna (metadata, jwks) ou (None, None) em caso de erro de configuração.
    """
    try:
        import requests

        meta_url = st.secrets["auth"]["azure"]["server_metadata_url"]
        metadata = requests.get(meta_url, timeout=5).json()
        jwks = requests.get(metadata["jwks_uri"], timeout=5).json()
        return metadata, jwks
    except Exception:
        _log.exception("Falha ao carregar metadados/JWKS do tenant Azure.")
        return None, None


def _criar_cliente_oauth():
    """
    Cria uma OAuth2Session NOVA a cada chamada (não cacheada).

    Cada tentativa de login/callback usa sua própria instância, evitando
    compartilhamento de estado mutável entre sessões de usuários.
    """
    from authlib.integrations.requests_client import OAuth2Session

    return OAuth2Session(
        client_id=st.secrets["auth"]["azure"]["client_id"],
        client_secret=st.secrets["auth"]["azure"]["client_secret"],
        scope="openid email profile",
        redirect_uri=st.secrets["auth"]["redirect_uri"],
    )


def _renderizar_tela_login(auth_url):
    """Tela de login centralizada -- mostrada quando não autenticado."""
    st.markdown(
        "<style>"
        "[data-testid='stSidebar']{display:none;}"
        "[data-testid='stSidebarNav']{display:none;}"
        "</style>",
        unsafe_allow_html=True,
    )

    logo_b64 = carregar_logo_b64(LOGO_PATH)
    logo_html = (
        f"<img src='data:image/png;base64,{logo_b64}' width='160' "
        f"style='margin-bottom:24px;'>" if logo_b64 else ""
    )

    st.markdown(
        f"""
<div style='display:flex; flex-direction:column; align-items:center;
            justify-content:center; min-height:60vh; text-align:center;'>
  {logo_html}
  <h1 style='margin-bottom:8px;'>
    <strong>
      <span style='color:black;'>Vej</span><span style='color:red;'>AI</span>
    </strong>
  </h1>
  <h4 style='color:#475569; font-weight:400; margin-bottom:32px;'>
    Análise de documentos PDF
  </h4>
  <p style='color:#64748b; margin-bottom:32px;'>
    Faça login com sua conta institucional para continuar.
  </p>
  <a href="{auth_url}" target="_self" style="
      display:inline-block; padding:12px 32px;
      background-color:#0078d4; color:white;
      text-decoration:none; border-radius:4px;
      font-weight:500; font-size:1.05em;">
    Entrar com Microsoft
  </a>
</div>
""",
        unsafe_allow_html=True,
    )


def _extrair_claims(token, metadata, jwks):
    """
    Valida o id_token (iss, aud e nonce) e retorna {"name", "email"}.

    - iss: deve ser o issuer do tenant.
    - aud: deve ser o client_id desta aplicação (impede aceitar tokens
      emitidos para outro cliente).
    - nonce: quando há nonce guardado na sessão (fluxo de login recém-feito),
      deve bater com o do token -- proteção contra replay/confusão.
    """
    try:
        from authlib.jose import jwt

        client_id = st.secrets["auth"]["azure"]["client_id"]
        nonce_esperado = st.session_state.get("oauth_nonce")

        claims_options = {
            "iss": {"essential": True, "values": [metadata["issuer"]]},
            "aud": {"essential": True, "values": [client_id]},
        }
        if nonce_esperado:
            claims_options["nonce"] = {
                "essential": True, "values": [nonce_esperado]
            }

        user_info = jwt.decode(
            token["id_token"],
            key=jwks,
            claims_options=claims_options,
        )
        user_info.validate()

        email = (
            user_info.get("email")
            or user_info.get("preferred_username")
            or user_info.get("upn")
            or ""
        )
        return {
            "name": user_info.get("name", "Usuário"),
            "email": email,
        }
    except Exception:
        _log.info("id_token inválido/expirado ou claims não validados; novo login.")
        st.warning("Sessão expirada ou inválida. Por favor, faça login novamente.")
        st.session_state.pop("token", None)
        st.rerun()


def autenticar_usuario():
    """
    Autentica o usuário via OAuth2/OIDC (Azure AD) ou modo visitante.

    Em DESENVOLVIMENTO com ENABLE_AUTH=false, retorna visitante sem login.
    Em ambientes protegidos (produção/homologação), a autenticação é
    OBRIGATÓRIA: se não estiver corretamente habilitada, falha fechada.

    Retorna dict {"name": ..., "email": ...} ou chama st.stop().
    """
    # Falha fechada: auth desligada só é aceitável em DESENVOLVIMENTO.
    if not ENABLE_AUTH:
        if APP_ENVIRONMENT in _AMBIENTES_PROTEGIDOS:
            _log.error(
                "ENABLE_AUTH=false em ambiente protegido (%s): acesso bloqueado.",
                APP_ENVIRONMENT,
            )
            st.error(
                "Acesso bloqueado: a autenticação institucional é obrigatória "
                "neste ambiente e não está habilitada corretamente. "
                "Contate a equipe responsável."
            )
            st.stop()
        return {"name": "Visitante", "email": "visitante@local"}

    metadata, jwks = _carregar_metadata_jwks()
    if metadata is None or jwks is None:
        # Falha fechada: sem metadados/JWKS não há autenticação segura.
        st.error(
            "Não foi possível inicializar a autenticação. Verifique a "
            "configuração em `.streamlit/secrets.toml` e o registro do "
            "aplicativo no Azure AD."
        )
        st.stop()

    # 1. Já está autenticado nesta sessão?
    if "token" in st.session_state and st.session_state.token:
        return _extrair_claims(st.session_state.token, metadata, jwks)

    # 2. Voltando do Azure com ?code=...?
    if "code" in st.query_params:
        # Validação anti-CSRF: o state que volta tem que bater com o guardado.
        state_recebido = st.query_params.get("state")
        state_esperado = st.session_state.pop("oauth_state", None)
        if not state_esperado or state_recebido != state_esperado:
            _log.warning("Login rejeitado: state OAuth ausente ou divergente.")
            st.error("Não foi possível validar o login. Tente novamente.")
            st.query_params.clear()
            st.stop()

        try:
            cliente = _criar_cliente_oauth()
            token = cliente.fetch_token(
                metadata["token_endpoint"],
                code=st.query_params["code"],
                grant_type="authorization_code",
            )
            st.session_state.token = token
            # Registra o login no log de auditoria (claims já validam nonce/aud).
            try:
                from core.logger import log_login
                claims = _extrair_claims(token, metadata, jwks)
                log_login(claims)
            except Exception:
                pass
            st.query_params.clear()
            st.rerun()
        except Exception:
            _log.exception("Falha ao trocar code por token no login OAuth.")
            st.error("Não foi possível concluir o login. Tente novamente.")
            st.stop()

    # 3. Não autenticado: gera state+nonce, guarda na sessão e monta a URL.
    state = _secrets.token_urlsafe(32)
    nonce = _secrets.token_urlsafe(32)
    st.session_state["oauth_state"] = state
    st.session_state["oauth_nonce"] = nonce

    cliente = _criar_cliente_oauth()
    auth_url, _ = cliente.create_authorization_url(
        metadata["authorization_endpoint"],
        state=state,
        nonce=nonce,
    )
    _renderizar_tela_login(auth_url)
    st.stop()
