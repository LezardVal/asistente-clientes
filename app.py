import base64
import copy
import html
import json
import mimetypes
import os
import random
import re
import unicodedata
import streamlit as st
import streamlit.components.v1 as components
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
SPINTAX_FILENAME = "spintax_config.json"

DEFAULT_SPINTAX_CONFIG = {
    "saludos": "{¡Hola{nombre}!|Hola{nombre}, ¿cómo estás?|¡Buenas{nombre}!|¡Hola{nombre}, qué tal?}",
    "escenarios": {
        "Disponibilidad con opciones": "{Para esas fechas tenemos disponible:|¡Sí! Hoy contamos con estas opciones para ti:|Con gusto, para esa consulta te puedo ofrecer:}",
        "Sin disponibilidad": "{Gracias por escribirnos. Por el momento no tenemos disponibilidad para esas fechas|Qué pena, para esas fechas ya estamos completos}, {pero si tienes flexibilidad en las fechas avísame y lo revisamos.|si te sirve otra fecha cercana con gusto la revisamos.}",
        "Consulta general / Info": "{Con gusto te comparto la información:|¡Claro! Aquí tienes los detalles:}",
    },
    "intro_ig_debajo": "{Aquí puedes ver fotos y videos en nuestro Instagram:|Te dejo los enlaces de Instagram para que conozcas cada espacio:|Puedes ver cada espacio en nuestro Instagram:}",
    "cierres": "{¿Cuál de estas opciones te llama más la atención?|¿Te gustaría que te reserve alguna?|¿Para qué fechas exactas y cuántas personas estarías buscando?|Avísame cuál te gusta más y te paso los detalles para reservar.}",
    "alojamientos": {},
}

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

def slugify_nombre(nombre):
    """Convierte el nombre de un alojamiento en un identificador seguro para archivos."""
    norm = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", norm.lower()).strip("-")
    return slug or "alojamiento"

def resolver_spintax(texto, nombre_cliente=""):
    """Resuelve spintax anidado {opción A|opción B} y reemplaza {nombre}."""
    if not texto:
        return ""
    nombre_limpio = nombre_cliente.strip()
    resultado = texto.replace("{nombre}", f" {nombre_limpio}" if nombre_limpio else "")
    patron = re.compile(r"\{([^{}]*\|[^{}]*)\}")
    for _ in range(50):
        nuevo = patron.sub(lambda m: random.choice(m.group(1).split("|")), resultado)
        if nuevo == resultado:
            break
        resultado = nuevo
    # Limpia espacios duplicados preservando saltos de línea
    lineas = [re.sub(r" {2,}", " ", linea).strip() for linea in resultado.splitlines()]
    return "\n".join(lineas).strip()

def cargar_spintax_config():
    """Carga spintax_config.json desde Hugging Face o devuelve la configuración por defecto."""
    base = copy.deepcopy(DEFAULT_SPINTAX_CONFIG)
    try:
        ruta = hf_hub_download(
            repo_id=REPO_ID,
            filename=SPINTAX_FILENAME,
            repo_type="dataset",
            token=HF_TOKEN,
            force_download=True
        )
        with open(ruta, "r", encoding="utf-8") as f:
            datos = json.load(f)
        if isinstance(datos, dict):
            for clave, valor in datos.items():
                if clave in ("escenarios", "alojamientos") and isinstance(valor, dict):
                    base[clave].update(valor)
                else:
                    base[clave] = valor
    except Exception:
        pass
    return base

def guardar_spintax_config(config):
    """Guarda spintax_config.json en el dataset privado de Hugging Face."""
    contenido = json.dumps(config, ensure_ascii=False, indent=2)
    hf_api.upload_file(
        path_or_fileobj=contenido.encode("utf-8"),
        path_in_repo=SPINTAX_FILENAME,
        repo_id=REPO_ID,
        repo_type="dataset",
        commit_message="Actualización de plantillas Spintax y fotos desde la app"
    )

@st.cache_data(show_spinner=False)
def cargar_foto_bytes(foto_path):
    """Descarga y cachea los bytes de la foto de un alojamiento desde Hugging Face."""
    try:
        ruta = hf_hub_download(
            repo_id=REPO_ID,
            filename=foto_path,
            repo_type="dataset",
            token=HF_TOKEN,
            force_download=True
        )
        with open(ruta, "rb") as f:
            return f.read()
    except Exception:
        return None

def guardar_foto_alojamiento(nombre, file_bytes, filename_orig):
    """Sube 1 foto por alojamiento a fotos/<slug>.<ext> en Hugging Face."""
    ext = os.path.splitext(filename_orig or "")[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        ext = ".jpg"
    foto_path = f"fotos/{slugify_nombre(nombre)}{ext}"
    hf_api.upload_file(
        path_or_fileobj=file_bytes,
        path_in_repo=foto_path,
        repo_id=REPO_ID,
        repo_type="dataset",
        commit_message=f"Foto actualizada para {nombre}"
    )
    cargar_foto_bytes.clear()
    return foto_path

def construir_respuesta_spintax(
    config,
    escenario,
    alojamientos_sel,
    nombre_cliente="",
    incluir_saludo=True,
    incluir_intro=True,
    incluir_cierre=True,
    modo_ig="Dentro de cada alojamiento",
    dato_extra="",
):
    """Ensambla de forma modular la respuesta final aplicando Spintax a cada bloque."""
    partes = []
    aloj_meta = config.get("alojamientos", {})

    # 1. Saludo + Intro
    encabezado = []
    if incluir_saludo and config.get("saludos", "").strip():
        encabezado.append(resolver_spintax(config["saludos"], nombre_cliente))
    intro_tpl = config.get("escenarios", {}).get(escenario, "")
    if incluir_intro and intro_tpl.strip():
        encabezado.append(resolver_spintax(intro_tpl, nombre_cliente))
    if encabezado:
        partes.append("\n".join(encabezado))

    # 2. Alojamientos seleccionados (prioriza descripción Spintax propia; si está vacía, usa reglas.md)
    links_ig_final = []
    if alojamientos_sel:
        lineas_aloj = []
        for nombre, detalle in alojamientos_sel:
            meta_unidad = aloj_meta.get(nombre, {})
            desc_custom = meta_unidad.get("descripcion_spintax", "").strip()
            texto_base = desc_custom if desc_custom else detalle
            detalle_resuelto = resolver_spintax(texto_base, nombre_cliente)
            ig_link = meta_unidad.get("ig_link", "").strip()
            if desc_custom and detalle_resuelto.startswith(("•", "-", "*")):
                bloque = detalle_resuelto
            else:
                bloque = f"• {nombre}: {detalle_resuelto}"
            if ig_link:
                if modo_ig == "Dentro de cada alojamiento":
                    bloque += f"\n  📸 Ver en IG: {ig_link}"
                elif modo_ig == "Debajo del texto":
                    links_ig_final.append(f"• {nombre}: {ig_link}")
            lineas_aloj.append(bloque)
        partes.append("\n\n".join(lineas_aloj))

    # 3. Dato puntual opcional
    if dato_extra.strip():
        partes.append(resolver_spintax(dato_extra.strip(), nombre_cliente))

    # 4. Links de IG agrupados debajo (si aplica)
    if modo_ig == "Debajo del texto" and links_ig_final:
        intro_ig = resolver_spintax(config.get("intro_ig_debajo", ""), nombre_cliente)
        bloque_ig = (f"{intro_ig}\n" if intro_ig else "") + "\n".join(links_ig_final)
        partes.append(bloque_ig)

    # 5. Cierre
    if incluir_cierre and config.get("cierres", "").strip():
        partes.append(resolver_spintax(config["cierres"], nombre_cliente))

    return "\n\n".join([p for p in partes if p.strip()])

def render_tarjeta_foto_movil(nombre, foto_bytes, foto_path, idx):
    """Muestra la foto del alojamiento con botón Copiar foto (PNG), Compartir (Android) y long-press nativo."""
    mime, _ = mimetypes.guess_type(foto_path)
    if not mime or not mime.startswith("image/"):
        mime = "image/jpeg"
    b64 = base64.b64encode(foto_bytes).decode("ascii")
    data_uri = f"data:{mime};base64,{b64}"
    nombre_html = html.escape(nombre)
    nombre_js = json.dumps(slugify_nombre(nombre) + ".png")
    titulo_js = json.dumps(nombre)
    uid = f"foto_{idx}_{abs(hash(foto_path)) % 100000}"

    tarjeta_html = f"""
    <div style="border:1px solid #d0d7de; border-radius:12px; padding:10px; background:#ffffff; font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;">
      <div style="font-weight:600; font-size:15px; margin-bottom:8px; color:#1f2328;">📷 {nombre_html}</div>
      <img id="{uid}_img" src="{data_uri}" alt="{nombre_html}"
           style="width:100%; max-height:240px; object-fit:cover; border-radius:8px; display:block; margin-bottom:8px;" />
      <div style="display:flex; gap:8px; flex-wrap:wrap;">
        <button id="{uid}_copy" type="button"
                style="flex:1; min-width:130px; padding:10px 12px; border:none; border-radius:8px; background:#0f766e; color:#fff; font-size:14px; font-weight:600; cursor:pointer;">
          📋 Copiar foto
        </button>
        <button id="{uid}_share" type="button"
                style="flex:1; min-width:130px; padding:10px 12px; border:1px solid #0f766e; border-radius:8px; background:#fff; color:#0f766e; font-size:14px; font-weight:600; cursor:pointer; display:none;">
          📤 Compartir
        </button>
      </div>
      <div id="{uid}_msg" style="margin-top:6px; font-size:12px; color:#57606a;">
        Tip Android: si prefieres, mantén presionada la foto → <b>Copiar imagen</b> y pégala en WhatsApp.
      </div>
    </div>
    <script>
      (function() {{
        const img = document.getElementById("{uid}_img");
        const btnCopy = document.getElementById("{uid}_copy");
        const btnShare = document.getElementById("{uid}_share");
        const msg = document.getElementById("{uid}_msg");

        function toPngBlob() {{
          return new Promise((resolve, reject) => {{
            const canvas = document.createElement("canvas");
            canvas.width = img.naturalWidth || img.width;
            canvas.height = img.naturalHeight || img.height;
            const ctx = canvas.getContext("2d");
            ctx.drawImage(img, 0, 0);
            canvas.toBlob((blob) => {{
              if (blob) resolve(blob);
              else reject(new Error("No se pudo convertir a PNG"));
            }}, "image/png");
          }});
        }}

        btnCopy.addEventListener("click", async () => {{
          try {{
            if (!navigator.clipboard || typeof ClipboardItem === "undefined") {{
              throw new Error("API de portapapeles no disponible");
            }}
            const blob = await toPngBlob();
            await navigator.clipboard.write([new ClipboardItem({{ "image/png": blob }})]);
            msg.style.color = "#1a7f37";
            msg.innerHTML = "✅ ¡Foto copiada! Pégala directo en WhatsApp.";
          }} catch (err) {{
            msg.style.color = "#9a6700";
            msg.innerHTML = "⚠️ Chrome bloqueó la copia automática. Mantén presionada la foto arriba → <b>Copiar imagen</b>.";
          }}
        }});

        if (navigator.share) {{
          btnShare.style.display = "block";
          btnShare.addEventListener("click", async () => {{
            try {{
              const blob = await toPngBlob();
              const file = new File([blob], {nombre_js}, {{ type: "image/png" }});
              if (navigator.canShare && navigator.canShare({{ files: [file] }})) {{
                await navigator.share({{ title: {titulo_js}, files: [file] }});
              }} else {{
                throw new Error("Compartir archivos no soportado aquí");
              }}
            }} catch (err) {{
              if (err && err.name !== "AbortError") {{
                msg.style.color = "#9a6700";
                msg.innerHTML = "⚠️ Usa mantener presionada la foto → <b>Copiar imagen</b> o descargar.";
              }}
            }}
          }});
        }}
      }})();
    </script>
    """
    components.html(tarjeta_html, height=365)

if "reglas_cache" not in st.session_state:
    st.session_state.reglas_cache = cargar_reglas()

if "spintax_config" not in st.session_state:
    st.session_state.spintax_config = cargar_spintax_config()

# --- INTERFAZ PRINCIPAL ---
st.title("💬 Respuestas a Clientes")

modelo = st.selectbox(
    "Modelo activo (para pestañas con IA):",
    [
        "openrouter/free",
        "deepseek/deepseek-r1:free",
        "qwen/qwen-2.5-72b-instruct:free",
    ]
)

tab_spintax, tab1, tab2, tab3 = st.tabs([
    "🎯 Respuesta Rápida",
    "🤖 Responder con IA",
    "🧠 Aprender de chat",
    "📝 Ver/Editar reglas",
])

# --- PESTAÑA 0: RESPUESTA RÁPIDA (SPINTAX MODULAR + FOTOS + IG) ---
with tab_spintax:
    alojamientos_sp = extraer_alojamientos(st.session_state.reglas_cache)
    cfg = st.session_state.spintax_config
    escenarios_dict = cfg.get("escenarios", DEFAULT_SPINTAX_CONFIG["escenarios"])
    aloj_meta = cfg.get("alojamientos", {})

    col_esc, col_nom = st.columns([3, 2])
    with col_esc:
        escenario_sel = st.selectbox(
            "Escenario:",
            list(escenarios_dict.keys()),
            key="sp_escenario"
        )
    with col_nom:
        nombre_cliente = st.text_input(
            "Nombre cliente (opcional):",
            placeholder="Ej: Carlos",
            key="sp_nombre"
        )

    seleccionados_sp = []
    with st.expander("🛏️ Alojamientos a incluir", expanded=True):
        if alojamientos_sp:
            if st.button("🧹 Desmarcar todos", key="sp_clear"):
                for idx_c in range(len(alojamientos_sp)):
                    st.session_state[f"sp_aloj_{idx_c}"] = False
                st.rerun()
            cols_sp = st.columns(2)
            for idx, (nombre, detalle) in enumerate(alojamientos_sp.items()):
                meta = aloj_meta.get(nombre, {})
                iconos = ""
                if meta.get("foto_path"):
                    iconos += " 📷"
                if meta.get("ig_link"):
                    iconos += " 🔗"
                with cols_sp[idx % 2]:
                    if st.checkbox(f"{nombre}{iconos}", key=f"sp_aloj_{idx}", help=detalle):
                        seleccionados_sp.append((nombre, detalle))
        else:
            st.caption("No hay alojamientos en 'reglas.md'. Agrégalos bajo '## Alojamientos' con formato `- Nombre | Detalles`.")

    with st.expander("🧩 Bloques modulares y links de IG", expanded=False):
        b1, b2, b3 = st.columns(3)
        inc_saludo = b1.checkbox("Saludo", value=True, key="sp_inc_saludo")
        inc_intro = b2.checkbox("Intro", value=True, key="sp_inc_intro")
        inc_cierre = b3.checkbox("Cierre", value=True, key="sp_inc_cierre")

        modo_ig = st.radio(
            "Links de Instagram:",
            ["Dentro de cada alojamiento", "Debajo del texto", "Sin links de IG"],
            horizontal=True,
            key="sp_modo_ig"
        )

    dato_extra_sp = st.text_input(
        "Dato puntual opcional (fechas, precio total, promo):",
        placeholder="Ej: Total 2 noches: $80. Check-in desde las 2pm",
        key="sp_dato_extra"
    )

    if st.button("🎲 Generar / Variar respuesta", use_container_width=True, type="primary", key="sp_generar"):
        st.session_state.respuesta_spintax = construir_respuesta_spintax(
            config=cfg,
            escenario=escenario_sel,
            alojamientos_sel=seleccionados_sp,
            nombre_cliente=nombre_cliente,
            incluir_saludo=inc_saludo,
            incluir_intro=inc_intro,
            incluir_cierre=inc_cierre,
            modo_ig=modo_ig,
            dato_extra=dato_extra_sp,
        )
        st.session_state.spintax_aloj_generados = [n for n, _ in seleccionados_sp]

    if "respuesta_spintax" in st.session_state and st.session_state.respuesta_spintax:
        st.success("Texto listo (toca el ícono de copiar arriba a la derecha):")
        st.code(st.session_state.respuesta_spintax, language=None, wrap_lines=True)

    # Fotos de los alojamientos marcados actualmente (para copiar y pegar en WhatsApp)
    nombres_para_fotos = [n for n, _ in seleccionados_sp] or st.session_state.get("spintax_aloj_generados", [])
    fotos_disponibles = [
        (n, aloj_meta[n]["foto_path"])
        for n in nombres_para_fotos
        if n in aloj_meta and aloj_meta[n].get("foto_path")
    ]
    if fotos_disponibles:
        st.subheader("📸 Fotos listas para WhatsApp")
        for idx_f, (nombre_f, foto_path) in enumerate(fotos_disponibles):
            foto_bytes = cargar_foto_bytes(foto_path)
            if foto_bytes:
                render_tarjeta_foto_movil(nombre_f, foto_bytes, foto_path, idx_f)
            else:
                st.warning(f"No se pudo cargar la foto de '{nombre_f}' ({foto_path}).")

    st.divider()

    # Configuración de fotos, links IG y plantillas Spintax
    with st.expander("⚙️ Configurar fotos, links de IG y plantillas Spintax", expanded=False):
        st.markdown("#### 1. Foto, link de IG y descripción Spintax por alojamiento")
        if alojamientos_sp:
            aloj_editar = st.selectbox(
                "Selecciona un alojamiento:",
                list(alojamientos_sp.keys()),
                key="cfg_aloj_sel"
            )
            slug_editar = slugify_nombre(aloj_editar)
            meta_actual = aloj_meta.get(aloj_editar, {})
            desc_reglas_base = alojamientos_sp[aloj_editar]
            desc_sp_key = f"cfg_desc_sp_{slug_editar}"
            if desc_sp_key not in st.session_state:
                st.session_state[desc_sp_key] = meta_actual.get("descripcion_spintax", "")

            st.caption(f"Base en reglas.md: {desc_reglas_base}")
            desc_sp_actual = st.text_area(
                "Descripción Spintax (opcional, reemplaza el texto de reglas.md en Respuesta Rápida):",
                placeholder="Ej: {Es nuestro depto completo|Unidad ideal para 4 personas} con {cocina equipada y Smart TV|todo equipado y terraza}. Ref. 4 noches: $280.000.",
                height=110,
                key=desc_sp_key
            )
            if st.button("🪄 Sugerir Spintax con IA a partir de reglas.md", key=f"cfg_ai_sp_{slug_editar}"):
                with st.spinner("Generando borrador Spintax..."):
                    try:
                        prompt_sp = f"""Convierte la siguiente descripción de alojamiento en una sola versión usando sintaxis Spintax {{opción A|opción B}} para que suene cercana y natural en WhatsApp y no sea repetitiva.
Reglas:
- Mantén EXACTOS los precios, capacidades, camas, servicios y datos reales (no inventes ni cambies ningún número).
- Usa 3 a 5 bloques {{...|...}} bien distribuidos.
- Devuelve ÚNICAMENTE el texto Spintax listo, sin comillas ni explicaciones.

Alojamiento: {aloj_editar}
Descripción original: {desc_reglas_base}"""
                        res_sp = client.chat.completions.create(
                            model=modelo,
                            messages=[{"role": "user", "content": prompt_sp}],
                            temperature=0.5
                        )
                        st.session_state[desc_sp_key] = res_sp.choices[0].message.content.strip()
                        st.rerun()
                    except Exception as e:
                        st.error(f"Error al sugerir Spintax: {e}")

            ig_actual = st.text_input(
                "Link de Instagram:",
                value=meta_actual.get("ig_link", ""),
                placeholder="https://www.instagram.com/p/...",
                key=f"cfg_ig_{slug_editar}"
            )
            if meta_actual.get("foto_path"):
                preview_bytes = cargar_foto_bytes(meta_actual["foto_path"])
                if preview_bytes:
                    st.image(preview_bytes, caption=f"Foto actual: {aloj_editar}", use_container_width=True)

            archivo_foto = st.file_uploader(
                "Subir o reemplazar foto (1 por alojamiento):",
                type=["jpg", "jpeg", "png", "webp"],
                key=f"cfg_foto_{slug_editar}"
            )

            col_g1, col_g2 = st.columns(2)
            if col_g1.button("💾 Guardar alojamiento", use_container_width=True, type="primary", key="cfg_save_media"):
                try:
                    nuevo_cfg = copy.deepcopy(st.session_state.spintax_config)
                    nuevo_meta = nuevo_cfg.setdefault("alojamientos", {}).get(aloj_editar, {})
                    nuevo_meta["ig_link"] = ig_actual.strip()
                    if desc_sp_actual.strip():
                        nuevo_meta["descripcion_spintax"] = desc_sp_actual.strip()
                    else:
                        nuevo_meta.pop("descripcion_spintax", None)
                    if archivo_foto is not None:
                        with st.spinner("Subiendo foto a Hugging Face..."):
                            foto_path_nuevo = guardar_foto_alojamiento(
                                aloj_editar,
                                archivo_foto.getvalue(),
                                archivo_foto.name
                            )
                            nuevo_meta["foto_path"] = foto_path_nuevo
                    nuevo_cfg["alojamientos"][aloj_editar] = nuevo_meta
                    guardar_spintax_config(nuevo_cfg)
                    st.session_state.spintax_config = nuevo_cfg
                    st.success(f"✅ Guardado para '{aloj_editar}'.")
                    st.rerun()
                except Exception as e:
                    st.error(f"Error al guardar: {e}")

            if meta_actual.get("foto_path") and col_g2.button("🗑️ Quitar foto", use_container_width=True, key="cfg_del_foto"):
                try:
                    nuevo_cfg = copy.deepcopy(st.session_state.spintax_config)
                    if aloj_editar in nuevo_cfg.get("alojamientos", {}):
                        nuevo_cfg["alojamientos"][aloj_editar].pop("foto_path", None)
                        guardar_spintax_config(nuevo_cfg)
                        st.session_state.spintax_config = nuevo_cfg
                        st.success("Foto desvinculada.")
                        st.rerun()
                except Exception as e:
                    st.error(f"Error al quitar foto: {e}")
        else:
            st.caption("Primero agrega alojamientos en `Ver/Editar reglas` bajo `## Alojamientos`.")

        st.markdown("---")
        st.markdown("#### 2. Plantillas Spintax")
        st.caption("Usa `{opción 1|opción 2}` para variar frases y `{nombre}` para insertar el nombre del cliente.")

        if st.button("🔄 Recargar configuración desde Hugging Face", key="cfg_reload_sp"):
            st.session_state.spintax_config = cargar_spintax_config()
            st.toast("Configuración Spintax recargada.")
            st.rerun()

        tpl_saludos = st.text_area("Saludos:", value=cfg.get("saludos", ""), height=75, key="tpl_saludos")
        tpl_escenarios_edit = {}
        for nom_esc, val_esc in escenarios_dict.items():
            tpl_escenarios_edit[nom_esc] = st.text_area(
                f"Intro — {nom_esc}:",
                value=val_esc,
                height=75,
                key=f"tpl_esc_{slugify_nombre(nom_esc)}"
            )
        tpl_ig_debajo = st.text_area(
            "Intro links de IG (cuando van debajo):",
            value=cfg.get("intro_ig_debajo", ""),
            height=70,
            key="tpl_ig_debajo"
        )
        tpl_cierres = st.text_area("Cierres:", value=cfg.get("cierres", ""), height=85, key="tpl_cierres")

        nuevo_esc_nombre = st.text_input(
            "Agregar nuevo escenario (opcional):",
            placeholder="Ej: Cómo reservar",
            key="tpl_nuevo_esc_nom"
        )
        nuevo_esc_texto = st.text_input(
            "Texto Spintax del nuevo escenario:",
            placeholder="Ej: {Para reservar solo necesitamos:|Puedes apartar tu estadía así:}",
            key="tpl_nuevo_esc_txt"
        )

        if st.button("💾 Guardar plantillas Spintax", type="primary", use_container_width=True, key="cfg_save_tpl"):
            try:
                nuevo_cfg = copy.deepcopy(st.session_state.spintax_config)
                nuevo_cfg["saludos"] = tpl_saludos.strip()
                nuevo_cfg["escenarios"] = {k: v.strip() for k, v in tpl_escenarios_edit.items()}
                if nuevo_esc_nombre.strip() and nuevo_esc_texto.strip():
                    nuevo_cfg["escenarios"][nuevo_esc_nombre.strip()] = nuevo_esc_texto.strip()
                nuevo_cfg["intro_ig_debajo"] = tpl_ig_debajo.strip()
                nuevo_cfg["cierres"] = tpl_cierres.strip()
                guardar_spintax_config(nuevo_cfg)
                st.session_state.spintax_config = nuevo_cfg
                st.success("✅ Plantillas Spintax guardadas en Hugging Face.")
                st.rerun()
            except Exception as e:
                st.error(f"Error al guardar plantillas: {e}")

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
