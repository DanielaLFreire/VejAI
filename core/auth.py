"""
Autenticação OAuth2 (Azure AD) e utilidades relacionadas.

Implementação simplificada do fluxo authorization-code:
  1. ENABLE_AUTH=false → modo visitante.
  2. Sessão já tem token → valida e devolve claims.
  3. URL com ?code= → callback do Azure, troca code por token.
  4. Caso contrário → tela de login, interrompe execução.
"""

import base64
from pathlib import Path

import streamlit as st

from core.config import ENABLE_AUTH, LOGO_PATH


@st.cache_data
def carregar_logo_b64(logo_path):
    """Carrega a logo em base64 para embutir em HTML inline."""
    p = Path(logo_path)
    if not p.exists():
        return None
    with open(p, "rb") as f:
        return base64.b64encode(f.read()).decode()


@st.cache_resource
def _inicializar_cliente_oauth():
    """
    Cria cliente OAuth2 e busca metadados/JWKs do tenant Azure.

    Cacheado: roda uma única vez no boot do servidor. Os metadados
    praticamente não mudam, e os JWKs têm TTL longo.

    Retorna (client, metadata, jwks) ou (None, None, None) em caso
    de erro de configuração.
    """
    try:
        from authlib.integrations.requests_client import OAuth2Session
        import requests

        meta_url = st.secrets["auth"]["azure"]["server_metadata_url"]
        client_id = st.secrets["auth"]["azure"]["client_id"]
        client_secret = st.secrets["auth"]["azure"]["client_secret"]
        redirect_uri = st.secrets["auth"]["redirect_uri"]

        metadata = requests.get(meta_url, timeout=5).json()
        jwks = requests.get(metadata["jwks_uri"], timeout=5).json()

        client = OAuth2Session(
            client_id=client_id,
            client_secret=client_secret,
            scope="openid email profile",
            redirect_uri=redirect_uri,
        )
        return client, metadata, jwks
    except Exception as e:
        st.error(
            "Não foi possível inicializar a autenticação. "
            "Verifique as configurações em `.streamlit/secrets.toml` "
            "e o registro do aplicativo no Azure AD."
        )
        st.caption(f"Detalhe técnico: {e}")
        return None, None, None


def _renderizar_tela_login(auth_url):
    """Tela de login centralizada — mostrada quando não autenticado."""
    # Esconde sidebar e nav nesta tela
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
    """Valida id_token e retorna {"name", "email"} dos claims."""
    try:
        from authlib.jose import jwt

        claims_options = {
            "iss": {"essential": True, "values": [metadata["issuer"]]}
        }
        user_info = jwt.decode(
            token["id_token"],
            key=jwks,
            claims_options=claims_options,
        )
        user_info.validate()

        # Microsoft pode devolver email em campos diferentes dependendo
        # da configuração do tenant.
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
    except Exception as e:
        st.warning("Sessão expirada. Por favor, faça login novamente.")
        st.caption(f"Detalhe técnico: {e}")
        st.session_state.pop("token", None)
        st.rerun()


def autenticar_usuario():
    """
    Autentica o usuário via OAuth2 (Azure AD) ou modo visitante.

    Quando ENABLE_AUTH=false, retorna visitante sem login.
    Quando ENABLE_AUTH=true, exige login institucional.

    Retorna dict {"name": ..., "email": ...} ou chama st.stop().
    """
    if not ENABLE_AUTH:
        return {"name": "Visitante", "email": "visitante@local"}

    cliente, metadata, jwks = _inicializar_cliente_oauth()
    if cliente is None:
        st.stop()

    # 1. Já está autenticado nesta sessão?
    if "token" in st.session_state and st.session_state.token:
        return _extrair_claims(st.session_state.token, metadata, jwks)

    # 2. Voltando do Azure com ?code=...?
    if "code" in st.query_params:
        try:
            token = cliente.fetch_token(
                metadata["token_endpoint"],
                code=st.query_params["code"],
                grant_type="authorization_code",
            )
            st.session_state.token = token
            # Registra o login no log de auditoria. Extrair claims aqui
            # (antes do rerun) garante que o evento tem o email.
            try:
                from core.logger import log_login
                claims = _extrair_claims(token, metadata, jwks)
                log_login(claims)
            except Exception:
                # Falha de log não pode impedir o login
                pass
            st.query_params.clear()
            st.rerun()
        except Exception as e:
            st.error("Não foi possível concluir o login. Tente novamente.")
            st.caption(f"Detalhe técnico: {e}")
            st.stop()

    # 3. Não autenticado: mostra tela de login.
    auth_url, _state = cliente.create_authorization_url(
        metadata["authorization_endpoint"]
    )
    _renderizar_tela_login(auth_url)
    st.stop()
