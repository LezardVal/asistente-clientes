import os
import streamlit as st
from openai import OpenAI
from huggingface_hub import HfApi, hf_hub_download

# --- CONFIGURACIÓN DE PÁGINA Y CSS MÓVIL ---
st.set_page_config(page_title="Respuestas a Clientes", page_icon="💬", layout="centered")

st.markdown("""
<style>
div[data-testid="stCode"] pre,
div[data-testid="stCode"] code {
    white-space: pre-wrap !important;
    word-break: break-word !important;
    overflow-x: hidden !important;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif !important;
    font-size: 16px !important;
    line-height: 1.5 !important;
}
div[data-testid="stCode"] button {
    opacity: 1 !important;
    transform: scale(1.15);
    top: 8px !important;
    right: 8px !important;
}
@media (max-width: 640px) {
    .block-container {
        padding-left: 0.9rem !important;
        padding-right: 0.9rem !important;
        padding-top: 1.2rem !important;
    }
    div[data-testid="stCode"] pre,
    div[data-testid="stCode"] code {
        font-size: 15px !important;
    }
}
</style>
""", unsafe_allow_html=True)

# --- VARIABLES DE ENTORNO ---
APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY") or os.environ.get("GROQ_API_KEY")
HF_TOKEN = os.environ.get("HF_TOKEN", "")
REPO_ID = "Lezaro/mis-reglas-clientes"  # Ajusta si tu dataset tiene otro nombre
FILENAME = "reglas.md"

# --- AUTENTICACIÓN SIMPLE ---
if "autenticado" not in st.session_state:
    st.session_state.autenticado = False

if not st.session_state.autenticado:
    st.title("🔒 Acceso Restringido")
    pwd = st.text_input("Contraseña:", type="password")
    if st.button("Entrar"):
        if pwd == APP_PASSWORD and APP_PASSWORD != "":
            st.session_state.autenticado = True
            st.rerun()
        else:
            st.error("Contraseña incorrecta.")
    st.stop()

# --- CLIENTES ---
client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=OPENROUTER_API_KEY,
)
hf_api = HfApi(token=HF_TOKEN)

# --- FUNCIONES DE REGLAS Y ALOJAMIENTOS ---
def cargar_reglas():
    try:
        ruta = hf_hub_download(
            repo_id=REPO_ID,
            filename=FILENAME,
            repo_type="dataset",
            token=HF_TOKEN,
            force_download=True
        )
        with open(ruta, "r", encoding="utf-8") as f:
            return f.read()
    except Exception:
        return "# Mis Reglas y Estilo\n- Tono amable y directo.\n\n## Alojamientos\n- Habitación Privada | Baño propio, WiFi. Tarifa: $40/noche.\n"

def guardar_reglas(nuevo_contenido):
    hf_api.upload_file(
        path_or_fileobj=nuevo_contenido.encode("utf-8"),
        path_in_repo=FILENAME,
        repo_id=REPO_ID,
        repo_type="dataset",
        commit_message="Actualización de reglas desde la app"
    )

def extraer_alojamientos(texto_reglas):
    """Lee las líneas debajo de '## Alojamientos' con formato '- Nombre | Detalles'."""
    alojamientos = {}
    en_seccion = False
    for linea in texto_reglas.splitlines():
        linea_limpia = linea.strip()
        if linea_limpia.lower().startswith("## alojamientos"):
            en_seccion = True
            continue
        if en_seccion:
            if linea_limpia.startswith("## "):
                break
            if linea_limpia.startswith("- ") and "|" in linea_limpia:
                partes = linea_limpia[2:].split("|", 1)
                nombre = partes[0].strip()
                detalle = partes[1].strip()
                if nombre:
                    alojamientos[nombre] = detalle
    return alojamientos

if "reglas_cache" not in st.session_state:
    st.session_state.reglas_cache = cargar_reglas()

# --- INTERFAZ PRINCIPAL ---
st.title("💬 Respuestas a Clientes")

modelo = st.selectbox(
    "Modelo activo:",
    [
        "openrouter/free",
        "deepseek/deepseek-r1:free",
        "qwen/qwen-2.5-72b-instruct:free",
    ]
)

tab1, tab2, tab3 = st.tabs(["⚡ Responder", "🧠 Aprender de chat", "📝 Ver/Editar reglas"])

# --- PESTAÑA 1: RESPONDER ---
with tab1:
    pregunta = st.text_area(
        "Pega la pregunta del cliente:",
        placeholder="Ej: Hola, ¿tienen disponibilidad para 2 personas este fin de semana y cuánto cuesta?",
        height=110
    )

    # Panel desplegable de alojamientos desde reglas.md
    alojamientos_dict = extraer_alojamientos(st.session_state.reglas_cache)
    seleccionados = []

    with st.expander("🛏️ Seleccionar alojamientos disponibles / a ofrecer", expanded=True):
        if alojamientos_dict:
            cols = st.columns(2)
            for idx, (nombre, detalle) in enumerate(alojamientos_dict.items()):
                with cols[idx % 2]:
                    if st.checkbox(nombre, key=f"aloj_{idx}", help=detalle):
                        seleccionados.append(f"- {nombre}: {detalle}")
        else:
            st.caption("No hay alojamientos configurados aún. Agrégalos en 'Ver/Editar reglas' bajo '## Alojamientos'.")

    dato_extra = st.text_input(
        "Dato puntual opcional (ej. nombre del cliente, fechas o promoción):",
        placeholder="Ej: Se llama Carlos, aplica 10% por 3 noches"
    )

    col1, col2 = st.columns(2)
    generar = col1.button("✨ Generar respuesta", use_container_width=True, type="primary")
    variante = col2.button("🔄 Otra variante", use_container_width=True)

    if generar or variante:
        if not pregunta.strip():
            st.warning("Escribe o pega primero la pregunta del cliente.")
        else:
            info_alojamientos = "\n".join(seleccionados) if seleccionados else "Ningún alojamiento específico marcado (usa solo las reglas generales o pide detalles si falta disponibilidad)."
            instruccion_variante = "Genera una redacción diferente pero manteniendo exactamente los mismos datos y políticas." if variante else ""

            prompt_sistema = f"""Eres un asistente de atención al cliente. Responde siguiendo estrictamente estas reglas, tono y políticas:

{st.session_state.reglas_cache}

REGLAS CRÍTICAS:
- Usa únicamente los datos de los alojamientos seleccionados para esta consulta y el dato puntual.
- No inventes tarifas, servicios ni disponibilidad que no aparezcan aquí.
- Responde directo con el mensaje listo para enviar al cliente (sin saludos meta ni explicaciones extra).
{instruccion_variante}"""

            prompt_usuario = f"""Consulta del cliente:
{pregunta}

Alojamientos marcados como disponibles / relevantes para responder:
{info_alojamientos}

Dato puntual adicional:
{dato_extra if dato_extra.strip() else "Ninguno"}"""

            with st.spinner("Redactando respuesta..."):
                try:
                    res = client.chat.completions.create(
                        model=modelo,
                        messages=[
                            {"role": "system", "content": prompt_sistema},
                            {"role": "user", "content": prompt_usuario}
                        ],
                        temperature=0.75 if variante else 0.5
                    )
                    st.session_state.ultima_respuesta = res.choices[0].message.content.strip()
                except Exception as e:
                    st.error(f"Error al consultar OpenRouter: {e}")

    if "ultima_respuesta" in st.session_state:
        st.success("Respuesta lista (toca el ícono de copiar arriba a la derecha del cuadro):")
        st.code(st.session_state.ultima_respuesta, language=None, wrap_lines=True)

# --- PESTAÑA 2: APRENDER DE CHAT ---
with tab2:
    chat_ejemplo = st.text_area(
        "Pega un chat real o una regla nueva en texto libre:",
        placeholder="Ej: Cliente: ¿Aceptan mascotas? Yo: Hola! Solo en habitaciones privadas con previo aviso...",
        height=160
    )
    if st.button("🔍 Analizar y aprender", type="primary"):
        if not chat_ejemplo.strip():
            st.warning("Pega primero una conversación o nota.")
        else:
            with st.spinner("Extrayendo reglas y actualizando..."):
                try:
                    prompt_aprendizaje = f"""Analiza el siguiente chat o nota y actualiza el documento de reglas existente.
Reglas actuales:
{st.session_state.reglas_cache}

Nuevo chat o nota:
{chat_ejemplo}

Instrucciones:
1. Extrae solo políticas útiles, tono o respuestas tipo nuevas.
2. Fusiona con lo existente sin duplicar reglas ni borrar la sección '## Alojamientos' ni su formato '- Nombre | Detalles'.
3. Devuelve ÚNICAMENTE el archivo Markdown completo actualizado, sin bloques ```markdown ni comentarios."""

                    res = client.chat.completions.create(
                        model=modelo,
                        messages=[{"role": "user", "content": prompt_aprendizaje}],
                        temperature=0.3
                    )
                    nuevas_reglas = res.choices[0].message.content.strip()
                    guardar_reglas(nuevas_reglas)
                    st.session_state.reglas_cache = nuevas_reglas
                    st.success("✅ Reglas actualizadas y guardadas en Hugging Face.")
                except Exception as e:
                    st.error(f"Error al actualizar reglas: {e}")

# --- PESTAÑA 3: VER/EDITAR REGLAS ---
with tab3:
    st.caption("Edita tus reglas o tus alojamientos (formato: `- Nombre | Detalles y tarifa`) desde PC o móvil.")
    if st.button("🔄 Cargar reglas actuales"):
        st.session_state.reglas_cache = cargar_reglas()
        st.toast("Reglas recargadas desde Hugging Face.")

    texto_editado = st.text_area("Contenido de reglas.md:", value=st.session_state.reglas_cache, height=340)
    if st.button("💾 Guardar cambios", type="primary"):
        try:
            guardar_reglas(texto_editado)
            st.session_state.reglas_cache = texto_editado
            st.success("✅ Cambios guardados correctamente.")
        except Exception as e:
            st.error(f"Error al guardar: {e}")
