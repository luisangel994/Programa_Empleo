# -*- coding: utf-8 -*-
"""
Motor Real de Extracción y Monitoreo de Empleo Público en Valencia
Perfil objetivo: Ingeniero Electrónico Industrial (UV) + FP Superior Automatización y Robótica.

Fuentes oficiales consultadas en directo:
1. Punto de Acceso General del Estado (administracion.gob.es - Exportador XML oficial)
2. BOE Datos Abiertos API (boe.es/datosabiertos/api/boe/sumario/{AAAAMMDD})
3. EMT Valencia (adeccoemtvalencia.iformalia.es)
4. FGV - Metrovalencia (fgv.es/la-empresa/trabaja-con-nosotros/convocatorias/convocatorias-en-proceso-fgv/)
5. Autoridad Portuaria de Valencia - Valenciaport (valenciaport.com/autoridad-portuaria/empleo/)
6. Red Eléctrica - Redeia (talento.carrerasenred.com)
7. EGEVASA - Ciclo del Agua Valencia (egevasa.es)
8. AENA Empleo Público (empleo.aena.es/empleo/PFSrv?accion=inicio)
"""

import io
import os
import re
import sys
import json
import hashlib
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, quote

import requests
from bs4 import BeautifulSoup

try:
    import pypdf
except ImportError:
    pypdf = None

from notifier import enviar_notificaciones

# En Windows Terminal, reconfigurar la codificación de la consola a UTF-8
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HISTORICO_FILE = os.path.join(BASE_DIR, "vistas.json")
OFERTAS_FILE = os.path.join(BASE_DIR, "ofertas.json")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-ES,es;q=0.9",
}

# Palabras clave fuertes (alta afinidad con Ingeniería Electrónica + Automatización)
STRONG_KEYWORDS = [
    "electronic", "automatiz", "robotic", "industrial", "mantenimiento",
    "gmao", "scada", "plc", "subestacion", "electromecanic", "electric",
    "electrotecnic", "instalacion", "infraestructura", "instrumentacion",
    "control", "diagnosis", "sistemas", "energia", "energetic", "telecomunic",
    "mecatronic", "proteccion", "traccion", "senalizacion", "edar", "depuradora",
    "potabiliz", "ingenier", "smart cit", "tic", "digital"
]

# Términos de exclusión (perfiles claramente ajenos a ingeniería/técnico industrial)
EXCLUDE_KEYWORDS = [
    "medico", "medicina", "enfermer", "sanitari", "abogad", "juridic",
    "psicolog", "trabajador social", "educador social", "auxiliar administrativ",
    "gestion administrativa", "conserje", "ordenanza", "policia local", "bombero",
    "limpieza", "cociner", "peluquer", "bibliotec", "archiver", "economico-financiero",
    "economico financiero", "auditoria", "recursos humanos", "astronom",
    "secretaria general", "dominio publico", "atencion al cliente",
    "conduccion y circulacion", "conductor", "periodismo", "comunicacion audiovisual",
    "veterinari", "farmaceutic", "odontolog", "fisioterap", "matron",
    "agricola", "agronom", "forestal", "biologi", "enfermeria", "prevencion de riesgos",
    "servicio de prevencion", "fisica de neutrinos", "ingenieria quimica"
]

VALENCIA_TERMS = [
    "valencia", "valenciana", "valenciano", "gandia", "sagunto", "sagunt",
    "paterna", "torrent", "ontinyent", "alzira", "xativa", "mislata",
    "burjassot", "manises", "quart de poblet", "eliana", "cheste", "cullera",
    "sueca", "requena", "utiel", "lliria", "catarroja", "aldaia", "alaquas",
    "xirivella", "gva", "generalitat valenciana", "upv", "universitat de valencia",
    "politecnica de valencia", "metrovalencia", "fgv", "emt valencia", "valenciaport",
    "egevasa", "emivasa"
]


def normalize_text(text):
    """Normaliza a minúsculas sin tildes para comparaciones fiables."""
    if not text:
        return ""
    nfkd = unicodedata.normalize("NFKD", str(text))
    return "".join(c for c in nfkd if not unicodedata.combining(c)).lower()


def make_id(prefix, raw):
    digest = hashlib.md5(raw.encode("utf-8")).hexdigest()[:10]
    return f"{prefix}-{digest}"


SPANISH_MONTHS = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4,
    "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
    "septiembre": 9, "setiembre": 9, "octubre": 10,
    "noviembre": 11, "diciembre": 12,
    "gener": 1, "febrer": 2, "marc": 3, "maig": 5,
    "juny": 6, "juliol": 7, "agost": 8, "setembre": 9,
    "novembre": 11, "desembre": 12,
}


def parse_es_date(date_str):
    """Convierte D/M/YYYY o DD/MM/YYYY a objeto date o None."""
    if not date_str:
        return None
    m = re.search(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", str(date_str))
    if not m:
        return None
    try:
        return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1))).date()
    except ValueError:
        return None


def parse_es_text_date(text):
    """Convierte fechas en texto español/valenciano ('30 de octubre de 2026') o DD/MM/YYYY a date."""
    if not text:
        return None
    d = parse_es_date(text)
    if d:
        return d
    norm = normalize_text(text)
    m = re.search(r"(\d{1,2})\s+(?:de\s+|d['’])([a-z]+)\s+(?:de\s+|del\s+)?(\d{4})", norm)
    if m:
        month = SPANISH_MONTHS.get(m.group(2))
        if month:
            try:
                return datetime(int(m.group(3)), month, int(m.group(1))).date()
            except ValueError:
                return None
    return None


def extract_pdf_text(url, timeout=15):
    """Descarga un PDF oficial y extrae su texto para verificar plazos reales. Devuelve (ok_http, text)."""
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        if r.status_code != 200:
            return False, ""
        if pypdf is None:
            return True, ""
        reader = pypdf.PdfReader(io.BytesIO(r.content))
        pages_text = []
        for page in reader.pages[:4]:
            pages_text.append(page.extract_text() or "")
        return True, "\n".join(pages_text)
    except Exception:
        return False, ""


def extract_deadline_from_text(text):
    """Busca una fecha límite de inscripción explícita dentro de un texto oficial."""
    if not text:
        return None
    patterns = [
        r"fecha\s+final\s+de\s+inscripci[oó]n\s*[:\-]?\s*([^\n|]{6,45})",
        r"data\s+final\s+d['’]inscripci[oó]\s*[:\-]?\s*([^\n|]{6,45})",
        r"periodo\s+de\s+inscripci[oó]n\s+del\s+\d{1,2}/\d{1,2}/\d{4}[^a]+a\s+(\d{1,2}/\d{1,2}/\d{4})",
        r"fecha\s+(?:fin|l[ií]mite)\s+(?:de\s+)?(?:inscripci[oó]n|solicitudes|presentaci[oó]n)\s*[:\-]?\s*([^\n|]{6,45})",
        r"\bfin\s*:\s*([^\n|]{6,55})",
        r"plazo\s+de\s+presentaci[oó]n[^.\n]{0,90}hasta\s+(?:el\s+)?(?:d[ií]a\s+)?([^\n.,;]{6,45})",
        r"hasta\s+(?:el\s+)?(?:d[ií]a\s+)?(\d{1,2}\s+(?:de\s+|d['’])[a-zA-ZáéíóúÁÉÍÓÚ]+\s+(?:de\s+)?\d{4})",
        r"hasta\s+(?:el\s+)?(?:d[ií]a\s+)?(\d{1,2}/\d{1,2}/\d{4})",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.I)
        if m:
            d = parse_es_text_date(m.group(1))
            if d:
                return d
    return None


def compute_match_score(title, description="", organism=""):
    """Calcula un % de adecuación real (70-99) según coincidencias con el perfil."""
    text = normalize_text(f"{title} {description} {organism}")
    score = 72
    high_value = [
        ("electronic", 10), ("automatiz", 10), ("robotic", 10), ("scada", 9),
        ("gmao", 9), ("plc", 9), ("subestacion", 9), ("electromecanic", 8),
        ("mantenimiento", 7), ("industrial", 7), ("ingenier", 6), ("sistemas", 5),
        ("instalacion", 5), ("infraestructura", 5), ("control", 4), ("diagnosis", 6),
        ("edar", 5), ("energia", 4), ("electric", 6), ("tecnic", 3)
    ]
    for kw, pts in high_value:
        if kw in text:
            score += pts
    return min(99, max(72, score))


def is_excluded(title, description=""):
    combined = normalize_text(f"{title} {description}")
    for bad in EXCLUDE_KEYWORDS:
        if bad in combined:
            return True
    return False


def is_relevant_profile(title, description="", extra=""):
    if is_excluded(title, description):
        return False
    combined = normalize_text(f"{title} {description} {extra}")
    return any(kw in combined for kw in STRONG_KEYWORDS)


def infer_category(organism, title=""):
    text = normalize_text(f"{organism} {title}")
    if any(k in text for k in ["ayuntamiento", "ajuntament", "diputacion", "diputacio"]):
        return "Ayuntamientos"
    if any(k in text for k in ["docent", "profesor", "educacio", "secundaria"]):
        return "Docencia"
    if any(k in text for k in ["generalitat", "gva", "universitat", "universidad", "upv", "uv"]):
        return "GVA / Universidades"
    if any(k in text for k in ["emt", "fgv", "ferrocarrils", "valenciaport", "puerto", "autoridad portuaria", "redeia", "red electrica", "egevasa", "emivasa", "ivace"]):
        return "Empresas Públicas"
    return "Estatales"


def infer_level(text):
    t = normalize_text(text)
    if any(k in t for k in ["a1", "licenciad", "master", "titulado superior", "doctor", "ingeniero industrial"]):
        return "A1 / Superior"
    if any(k in t for k in ["a2", "gp2", "grado", "ingeniero tecnico", "titulado medio", "titulado/a medio", "diplomad"]):
        return "A2 / Grado"
    if any(k in t for k in ["c1", "bachiller", "tecnico superior", "especialista", "fp", "nivel d"]):
        return "C1 / FP Superior"
    return "Técnico / Laboral"


def infer_languages(category, organism):
    org = normalize_text(organism)
    if category in ["Ayuntamientos", "GVA / Universidades", "Docencia"]:
        return ("C1 / B2 (Según bases GVA/Ayto.)", "Mérito valorable")
    if any(k in org for k in ["aena", "puerto", "valenciaport", "redeia", "red electrica"]):
        return ("No obligatorio", "Inglés B1/B2 (Valorado/Requerido)")
    if any(k in org for k in ["emt", "fgv", "egevasa"]):
        return ("B2 / C1 (Mérito habitual)", "Valorado según puesto")
    return ("No obligatorio (Ámbito Estatal)", "Inglés técnico valorado")


# ==============================================================================
# 1. PUNTO DE ACCESO GENERAL DEL ESTADO (administracion.gob.es - XML oficial)
# ==============================================================================
def fetch_pag_oficial():
    fuente_url = "https://administracion.gob.es/empleopublico/resultados-empleo"
    export_url = "https://administracion.gob.es/content/sling/endpoints/pag/front-elastic/empleo-elastic/exportar"
    headers = dict(HEADERS)
    headers.update({
        "Referer": fuente_url,
        "Origin": "https://administracion.gob.es",
    })

    queries = [
        {"type": "xml", "pag_provincia": "46", "pag_tipoPlazo": "1"},
        {"type": "xml", "pag_comunidadAutonoma": "10", "pag_tipoPlazo": "1"},
        {"type": "xml", "pag_tipoPlazo": "1", "pag_descripcion": "ingeniero"},
        {"type": "xml", "pag_tipoPlazo": "1", "pag_descripcion": "industrial"},
        {"type": "xml", "pag_tipoPlazo": "1", "pag_descripcion": "mantenimiento"},
        {"type": "xml", "pag_tipoPlazo": "1", "pag_descripcion": "electronico"},
    ]

    today = datetime.now().date()
    ofertas_by_id = {}
    ok = False

    for params in queries:
        try:
            r = requests.post(export_url, params=params, headers=headers, timeout=20)
            if r.status_code != 200 or not r.content.strip().startswith(b"<?xml"):
                continue
            ok = True
            root = ET.fromstring(r.content)
            for c in root.findall("convocatorias"):
                cid = (c.findtext("id") or "").strip()
                if not cid or cid in ofertas_by_id:
                    continue

                provincia = (c.findtext("provincia") or "").strip()
                ccaa = (c.findtext("comunidadautonoma") or "").strip()
                ambito = (c.findtext("ambito") or "").strip()
                organo = (c.findtext("organo") or "Administración Pública").strip()
                titulo = (c.findtext("titulo") or c.findtext("cuerpo") or "Convocatoria Pública").strip()
                grupo = (c.findtext("grupo") or "").strip()
                titulacion = (c.findtext("titulacion") or "").strip()
                observaciones = (c.findtext("observaciones") or "").strip()
                seleccion = (c.findtext("seleccion") or "Empleo Público").strip()
                via = (c.findtext("via") or "").strip()
                diario = (c.findtext("diariopublicacion") or "PAG").strip()
                plazas_num = (c.findtext("plazasconvocadas") or "").strip()

                disp = c.find("disposiciones")
                disp_desc = (disp.findtext("descripcion") or "").strip() if disp is not None else ""
                disp_url = (disp.findtext("masinformacion") or "").strip() if disp is not None else ""
                web_url = (c.findtext("direccioninternet") or "").strip()

                plazo_el = c.find("plazos")
                fecha_fin_raw = (plazo_el.findtext("fechafin") or "").strip() if plazo_el is not None else ""
                fecha_pub_raw = (c.findtext("fechapublicacion") or "").strip()

                # Comprobar fecha fin no vencida
                fin_date = parse_es_date(fecha_fin_raw)
                if fin_date and fin_date < today:
                    continue

                # Filtrar geográficamente: Provincia Valencia, ámbito Estatal, o Comunitat Valenciana con mención a Valencia/GVA
                prov_norm = normalize_text(provincia)
                ccaa_norm = normalize_text(ccaa)
                amb_norm = normalize_text(ambito)
                org_norm = normalize_text(organo)

                is_valencia = ("valencia" in prov_norm) or any(t in org_norm for t in ["valencia", "generalitat valenciana"])
                is_estatal = (not provincia and amb_norm in ["estatal", "nacional", ""]) or ("ministerio" in org_norm)
                if not (is_valencia or is_estatal):
                    continue

                # Excluir convocatorias solo de promoción interna (no acceso libre)
                viagrupo = (c.findtext("viagrupo") or "").strip()
                if "promocion interna" in normalize_text(via) and "libre" not in normalize_text(f"{via} {viagrupo}"):
                    continue

                # Filtrar por afinidad de perfil
                full_context = f"{titulacion} {observaciones} {disp_desc} {grupo}"
                if is_excluded(titulo, full_context):
                    continue

                # Si es estatal, exigimos coincidencia clara con ingeniería/técnico industrial
                if is_estatal and not is_valencia:
                    if not is_relevant_profile(titulo, full_context):
                        continue
                else:
                    # En Valencia admitimos también puestos técnicos/ingeniería/investigación técnica
                    if not (is_relevant_profile(titulo, full_context) or any(k in normalize_text(titulo) for k in ["tecnico", "ingenier", "especialista", "mantenimiento"])):
                        continue

                # Construir enlace válido
                url = web_url if web_url.startswith("http") else (disp_url if disp_url.startswith("http") else f"https://administracion.gob.es/empleopublico/resultados-empleo?pag_referencia={cid}")

                cat = infer_category(organo, titulo)
                val_req, eng_req = infer_languages(cat, organo)
                desc_parts = []
                if plazas_num:
                    desc_parts.append(f"Plazas: {plazas_num}.")
                if titulacion:
                    desc_parts.append(f"Titulación: {titulacion}")
                if observaciones:
                    desc_parts.append(observaciones[:220])
                elif disp_desc:
                    desc_parts.append(disp_desc[:220])

                ubicacion = provincia.title() if provincia else ("Estatal (con plaza en España/Valencia)" if is_estatal else ccaa.title())

                ofertas_by_id[cid] = {
                    "id": f"pag-{cid}",
                    "organismo": organo,
                    "categoria": cat,
                    "fuente": f"Punto de Acceso General ({diario})",
                    "fuente_url": fuente_url,
                    "titulo": titulo,
                    "descripcion": " ".join(desc_parts).strip() or f"Convocatoria publicada en {diario}.",
                    "nivel": infer_level(f"{grupo} {titulo} {titulacion}"),
                    "tipo": f"{seleccion.title()} ({via.title()})" if via else seleccion.title(),
                    "ubicacion": ubicacion,
                    "fecha_publicacion": parse_es_date(fecha_pub_raw).isoformat() if parse_es_date(fecha_pub_raw) else None,
                    "fecha_fin": fin_date.isoformat() if fin_date else None,
                    "plazo": f"Hasta {fecha_fin_raw}" if fecha_fin_raw else "Plazo abierto",
                    "estado": "open",
                    "valenciano": val_req,
                    "ingles": eng_req,
                    "match_score": compute_match_score(titulo, full_context, organo),
                    "url": url,
                }
        except Exception as e:
            print(f"⚠️ Error parcial consultando PAG ({params}): {e}")

    status = "ok" if ok else "error"
    return list(ofertas_by_id.values()), {
        "nombre": "Punto de Acceso General (AGE / DOGV / BOP / Ayuntamientos)",
        "url": fuente_url,
        "estado": status,
        "encontradas": len(ofertas_by_id),
    }


# ==============================================================================
# 2. BOE DATOS ABIERTOS API (boe.es/datosabiertos/api/boe/sumario/{AAAAMMDD})
# ==============================================================================
def fetch_boe_api(days_back=7):
    fuente_url = "https://www.boe.es/datosabiertos/api/boe/sumario/"
    today = datetime.now().date()
    ofertas = {}
    ok = False

    for delta in range(days_back):
        day = today - timedelta(days=delta)
        d_str = day.strftime("%Y%m%d")
        url = f"{fuente_url}{d_str}"
        try:
            r = requests.get(url, headers={**HEADERS, "Accept": "application/json"}, timeout=15)
            if r.status_code != 200:
                continue
            ok = True
            data = r.json()
            diarios = data.get("data", {}).get("sumario", {}).get("diario", [])
            if isinstance(diarios, dict):
                diarios = [diarios]
            for diario in diarios:
                secciones = diario.get("seccion", [])
                if isinstance(secciones, dict):
                    secciones = [secciones]
                for sec in secciones:
                    if sec.get("codigo") != "2B":
                        continue
                    deps = sec.get("departamento", [])
                    if isinstance(deps, dict):
                        deps = [deps]
                    for dep in deps:
                        dep_name = dep.get("nombre", "Administración del Estado")
                        epigs = dep.get("epigrafe", [])
                        if isinstance(epigs, dict):
                            epigs = [epigs]
                        for ep in epigs:
                            items = ep.get("item", [])
                            if isinstance(items, dict):
                                items = [items]
                            for it in items:
                                boe_id = it.get("identificador", "")
                                titulo = (it.get("titulo") or "").strip()
                                item_url = it.get("url_html") or it.get("url_pdf", {}).get("texto") or f"https://www.boe.es/diario_boe/txt.php?id={boe_id}"
                                if not boe_id or not titulo or boe_id in ofertas:
                                    continue

                                full_norm = normalize_text(f"{dep_name} {titulo}")
                                # Solo nos interesan convocatorias/procesos selectivos (no tribunales/correcciones menores)
                                if not any(w in full_norm for w in ["convoca", "proceso selectivo", "pruebas selectivas", "oferta de empleo", "plazas", "bolsa"]):
                                    continue
                                if is_excluded(titulo, dep_name):
                                    continue

                                in_valencia = any(v in full_norm for v in VALENCIA_TERMS)
                                is_tech = is_relevant_profile(titulo, dep_name)
                                is_docencia_fp = in_valencia and ("formacion profesional" in full_norm or "profesores de ensenanza secundaria" in full_norm)
                                # Mantener si es en Valencia + técnico/docencia FP, o estatal + alta relevancia ingeniería industrial/electrónica
                                if (in_valencia and is_tech) or is_docencia_fp:
                                    pass
                                elif any(k in full_norm for k in ["ingeniero industrial", "ingenieros industriales", "ingeniero tecnico industrial", "electrotecnic", "automatiz", "mantenimiento ferroviario", "adif", "aena"]):
                                    pass
                                else:
                                    continue

                                cat = infer_category(dep_name, titulo)
                                val_req, eng_req = infer_languages(cat, dep_name)

                                # Verificar página del BOE y extraer fecha fin real si consta
                                fin_date = None
                                try:
                                    r_det = requests.get(item_url, headers=HEADERS, timeout=12)
                                    if r_det.status_code == 404:
                                        continue
                                    if r_det.status_code == 200:
                                        det_soup = BeautifulSoup(r_det.text, "html.parser")
                                        det_text = det_soup.get_text(" ", strip=True)
                                        fin_date = extract_deadline_from_text(det_text)
                                except Exception:
                                    pass

                                if fin_date and fin_date < today:
                                    continue

                                plazo_str = (
                                    f"Hasta {fin_date.strftime('%d/%m/%Y')} (BOE)"
                                    if fin_date
                                    else f"Publicado BOE {day.strftime('%d/%m/%Y')}"
                                )

                                ofertas[boe_id] = {
                                    "id": f"boe-{boe_id}",
                                    "organismo": dep_name.title() if dep_name.isupper() else dep_name,
                                    "categoria": cat,
                                    "fuente": "BOE Datos Abiertos (Sección II.B)",
                                    "fuente_url": "https://www.boe.es/datosabiertos/",
                                    "titulo": titulo[:180] + ("..." if len(titulo) > 180 else ""),
                                    "descripcion": titulo,
                                    "nivel": infer_level(titulo),
                                    "tipo": "Convocatoria Oficial BOE",
                                    "ubicacion": "Valencia / Comunitat Valenciana" if in_valencia else "Ámbito Estatal",
                                    "fecha_publicacion": day.isoformat(),
                                    "fecha_fin": fin_date.isoformat() if fin_date else None,
                                    "plazo": plazo_str,
                                    "estado": "open",
                                    "valenciano": val_req,
                                    "ingles": eng_req,
                                    "match_score": compute_match_score(titulo, dep_name),
                                    "url": item_url,
                                }
        except Exception as e:
            print(f"⚠️ Error consultando BOE {d_str}: {e}")

    return list(ofertas.values()), {
        "nombre": "BOE Datos Abiertos (Oposiciones Sección II.B)",
        "url": "https://www.boe.es/datosabiertos/",
        "estado": "ok" if ok else "error",
        "encontradas": len(ofertas),
    }


# ==============================================================================
# 3. EMT VALENCIA (adeccoemtvalencia.iformalia.es)
# ==============================================================================
def fetch_emt_valencia():
    base_url = "https://adeccoemtvalencia.iformalia.es/"
    ofertas = {}
    ok = False
    today = datetime.now().date()

    for path in ["", "bolsas-empleo"]:
        try:
            r = requests.get(urljoin(base_url, path), headers=HEADERS, timeout=15)
            if r.status_code != 200:
                continue
            ok = True
            r.encoding = "utf-8"
            soup = BeautifulSoup(r.text, "html.parser")

            # Recorrer únicamente el bloque "CONVOCATORIAS ABIERTAS", ignorando "Convocatorias finalizadas"
            container = (
                soup.find("section", id="bolsas-de-empleo")
                or soup.find("section", class_="bulletin-board")
            )
            if not container:
                continue

            open_links = []
            in_open_section = False
            for child in container.children:
                if not getattr(child, "name", None):
                    continue
                child_norm = normalize_text(child.get_text(" ", strip=True))
                heading = child if child.name in ["h1", "h2", "h3", "h4"] else child.find(["h1", "h2", "h3", "h4"])
                heading_norm = normalize_text(heading.get_text(" ", strip=True)) if heading else ""

                # Detectar transiciones de sección (abiertas vs finalizadas)
                if heading and any(k in heading_norm for k in ["finalizad", "cerrad", "anteriores", "histor"]):
                    in_open_section = False
                    continue
                if heading and "abierta" in heading_norm and not child.find("a", href=re.compile(r"/anuncios/")):
                    in_open_section = True
                    continue
                if not heading and any(k in child_norm for k in ["convocatorias finalizadas", "convocatorias cerradas"]):
                    in_open_section = False
                    continue

                if in_open_section:
                    for a in child.find_all("a", href=True):
                        if "/anuncios/" in a["href"]:
                            open_links.append(a)

            for a in open_links:
                href = a["href"]
                full_url = urljoin(base_url, href)
                slug = href.rstrip("/").split("/")[-1]
                if slug in ofertas:
                    continue

                card = a.parent
                while card and not card.find(["h1", "h2", "h3", "h4", "h5"]):
                    card = card.parent
                    if not card or card.name in ["body", "main", "section"]:
                        break
                h = card.find(["h1", "h2", "h3", "h4", "h5"]) if card else None
                titulo = h.get_text(" ", strip=True) if h else slug.replace("-", " ").title()
                card_text = card.get_text(" ", strip=True) if card else titulo

                if not is_relevant_profile(titulo, card_text):
                    continue

                # Verificar detalle y plazo real en el enlace de inscripción de Adecco/iFormalia
                pub_date = None
                fin_date = None
                try:
                    rd = requests.get(full_url, headers=HEADERS, timeout=15)
                    if rd.status_code != 200:
                        continue
                    rd.encoding = "utf-8"
                    dsoup = BeautifulSoup(rd.text, "html.parser")
                    sol_link = dsoup.find("a", href=re.compile(r"inscripcion", re.I))
                    if sol_link and sol_link.get("href"):
                        rs = requests.get(urljoin(full_url, sol_link["href"]), headers=HEADERS, timeout=15)
                        if rs.status_code != 200:
                            continue
                        stext = BeautifulSoup(rs.text, "html.parser").get_text(" ", strip=True)
                        m_per = re.search(
                            r"periodo\s+de\s+inscripci[oó]n\s+del\s+(\d{1,2}/\d{1,2}/\d{4})[^a]+a\s+(\d{1,2}/\d{1,2}/\d{4})",
                            stext,
                            re.I,
                        )
                        if m_per:
                            pub_date = parse_es_date(m_per.group(1))
                            fin_date = parse_es_date(m_per.group(2))
                        else:
                            fin_date = extract_deadline_from_text(stext)
                        stext_norm = normalize_text(stext)
                        if not fin_date and any(k in stext_norm for k in ["plazo cerrado", "finalizad", "no disponible", "no existe"]):
                            continue
                except Exception:
                    pass

                # Descartar si la fecha límite real de inscripción ya venció
                if fin_date and fin_date < today:
                    continue

                vac_match = re.search(r"\((\d+\s+VACANTES?)\)", card_text, re.I)
                vac_str = vac_match.group(1).lower() if vac_match else "Convocatoria abierta"
                is_bolsa = "bolsa" in path or "bolsa" in normalize_text(titulo)
                plazo_str = f"Hasta {fin_date.strftime('%d/%m/%Y')}" if fin_date else "Convocatoria abierta en portal EMT"

                ofertas[slug] = {
                    "id": f"emt-{slug}",
                    "organismo": "EMT Valencia",
                    "categoria": "Empresas Públicas",
                    "fuente": "Portal Selección EMT Valencia (Adecco)",
                    "fuente_url": base_url,
                    "titulo": titulo.capitalize() if titulo.isupper() else titulo,
                    "descripcion": f"Proceso selectivo abierto en EMT València ({vac_str}). Consulta las bases completas y plazo de solicitud en el portal oficial.",
                    "nivel": infer_level(titulo),
                    "tipo": "Bolsa de Empleo" if is_bolsa else "Personal Laboral Fijo (Estructural)",
                    "ubicacion": "Valencia Capital",
                    "fecha_publicacion": pub_date.isoformat() if pub_date else None,
                    "fecha_fin": fin_date.isoformat() if fin_date else None,
                    "plazo": plazo_str,
                    "estado": "bolsa" if is_bolsa else "open",
                    "valenciano": "B2 / C1 (Mérito en fase concurso)",
                    "ingles": "B1 / B2 (Valorado según puesto)",
                    "match_score": compute_match_score(titulo, card_text + " gmao automatizacion", "EMT Valencia"),
                    "url": full_url,
                }
        except Exception as e:
            print(f"⚠️ Error consultando EMT Valencia ({path}): {e}")

    return list(ofertas.values()), {
        "nombre": "EMT Valencia (Portal Adecco / iFormalia)",
        "url": base_url,
        "estado": "ok" if ok else "error",
        "encontradas": len(ofertas),
    }


# ==============================================================================
# 4. FGV - METROVALENCIA (fgv.es/la-empresa/trabaja-con-nosotros/convocatorias/)
# ==============================================================================
def fetch_fgv():
    url = "https://www.fgv.es/la-empresa/trabaja-con-nosotros/convocatorias/convocatorias-en-proceso-fgv/"
    ofertas = {}
    ok = False
    today = datetime.now().date()
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        if r.status_code == 200:
            ok = True
            soup = BeautifulSoup(r.text, "html.parser")
            main = soup.find("main") or soup.find("article") or soup
            for a in main.find_all("a", href=True):
                href = urljoin(url, a["href"])
                titulo = a.get_text(" ", strip=True)
                if "/convocatorias-en-proceso-fgv/" not in href:
                    continue
                if href.rstrip("/") == url.rstrip("/"):
                    continue
                parts = [p for p in href.split("/") if p]
                # Solo páginas principales de cada convocatoria (no subpáginas de FAQ o aclaraciones)
                if len(parts) > 7 or len(titulo) < 20:
                    continue
                if any(x in normalize_text(titulo) for x in ["preguntas frecuentes", "aclaracion", "apertura plazo y formulario"]):
                    continue
                if not is_relevant_profile(titulo, href):
                    continue

                oid = make_id("fgv", href)
                if oid in ofertas:
                    continue

                # Verificar que la página existe (no 404) y comprobar plazo real de inscripción
                try:
                    rd = requests.get(href, headers=HEADERS, timeout=15)
                    if rd.status_code != 200:
                        continue
                    dsoup = BeautifulSoup(rd.text, "html.parser")
                    dmain = dsoup.find("main") or dsoup.find("article") or dsoup
                    dtext = dmain.get_text("\n", strip=True)
                except Exception:
                    continue

                fin_date = extract_deadline_from_text(dtext)
                inicio_date = None
                m_ini = re.search(r"\binicio\s*:\s*([^\n|]{6,55})", dtext, re.I)
                if m_ini:
                    inicio_date = parse_es_text_date(m_ini.group(1))

                # Si hay subpágina de plazo de inscripción y no se encontró fecha fin, consultarla
                if not fin_date:
                    sub_a = dmain.find("a", href=re.compile(r"(plazo|inscripcion)", re.I))
                    if sub_a and sub_a.get("href"):
                        try:
                            rs = requests.get(urljoin(href, sub_a["href"]), headers=HEADERS, timeout=12)
                            if rs.status_code == 200:
                                stext = (BeautifulSoup(rs.text, "html.parser").find("main") or BeautifulSoup(rs.text, "html.parser")).get_text("\n", strip=True)
                                fin_date = extract_deadline_from_text(stext)
                        except Exception:
                            pass

                # Si el plazo de presentación de solicitudes ya venció, descartar
                if fin_date and fin_date < today:
                    continue

                # Si no hay fecha fin abierta, descartar procesos que ya están en fase de listas/examen o cerrados
                dnorm = normalize_text(dtext)
                if not fin_date:
                    closed_signals = [
                        "plazo cerrado", "plazo finalizado", "lista provisional",
                        "lista definitiva", "admitidos", "excluidos", "baremacion",
                        "calificaciones", "resultados", "fecha de examen",
                        "constitucion de bolsa", "convocatoria cerrada",
                    ]
                    if any(sig in dnorm for sig in closed_signals):
                        continue
                    # Si solo menciona años de OEP antiguos sin aviso de plazo vigente, omitir
                    years_found = [int(y) for y in re.findall(r"\b(20\d{2})\b", dnorm)]
                    if years_found and max(years_found) < today.year:
                        continue

                is_bolsa = "bolsa" in normalize_text(titulo) and "plazas" not in normalize_text(titulo)
                plazo_str = f"Hasta {fin_date.strftime('%d/%m/%Y')}" if fin_date else "Plazo abierto en FGV"
                ofertas[oid] = {
                    "id": oid,
                    "organismo": "FGV (Metrovalencia)",
                    "categoria": "Empresas Públicas",
                    "fuente": "Portal Oficial FGV",
                    "fuente_url": url,
                    "titulo": titulo[:170] + ("..." if len(titulo) > 170 else ""),
                    "descripcion": titulo,
                    "nivel": infer_level(titulo),
                    "tipo": "Bolsa de Empleo Temporal" if is_bolsa else "Personal Laboral Fijo (Concurso-Oposición)",
                    "ubicacion": "Valencia y Provincia (Metrovalencia)",
                    "fecha_publicacion": inicio_date.isoformat() if inicio_date else None,
                    "fecha_fin": fin_date.isoformat() if fin_date else None,
                    "plazo": plazo_str,
                    "estado": "bolsa" if is_bolsa else "open",
                    "valenciano": "B2 / C1 (Mérito clave en baremo)",
                    "ingles": "No obligatorio",
                    "match_score": compute_match_score(titulo, href, "FGV"),
                    "url": href,
                }
    except Exception as e:
        print(f"⚠️ Error consultando FGV: {e}")

    return list(ofertas.values()), {
        "nombre": "FGV - Metrovalencia (Convocatorias en Proceso)",
        "url": url,
        "estado": "ok" if ok else "error",
        "encontradas": len(ofertas),
    }


# ==============================================================================
# 5. AUTORIDAD PORTUARIA DE VALENCIA - VALENCIAPORT
# ==============================================================================
def fetch_valenciaport():
    url = "https://www.valenciaport.com/autoridad-portuaria/empleo/"
    ofertas = {}
    ok = False
    today = datetime.now().date()
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        if r.status_code == 200:
            ok = True
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = urljoin(url, a["href"])
                if "/oferta-empleo/" not in href:
                    continue
                titulo = a.get_text(" ", strip=True)
                if len(titulo) < 8:
                    continue
                tnorm = normalize_text(titulo)
                # Excluir avisos generales y convocatorias internas (intraportuarias / promoción interna)
                if any(x in tnorm for x in [
                    "correccion de errores", "adecuacion de tramites",
                    "intraportuaria", "promocion interna", "movilidad interna",
                ]):
                    continue
                if not is_relevant_profile(titulo, href):
                    continue

                oid = make_id("vp", href)
                if oid in ofertas:
                    continue

                # Consultar ficha oficial del proceso para verificar que realmente sigue abierto a solicitudes
                try:
                    rd = requests.get(href, headers=HEADERS, timeout=15)
                    if rd.status_code != 200:
                        continue
                    dsoup = BeautifulSoup(rd.text, "html.parser")
                    dmain = dsoup.find("main") or dsoup.find("article") or dsoup
                    pdf_links = [
                        (x.get_text(" ", strip=True), urljoin(href, x["href"]))
                        for x in dmain.find_all("a", href=True)
                        if ".pdf" in x["href"].lower()
                    ]
                except Exception:
                    continue

                docs_norm = normalize_text(" ".join(txt for txt, _ in pdf_links))
                # Si está anulada, suspendida, finalizada o ya pasó la fase de inscripción (listas de admitidos/exámenes), descartar
                closed_or_past_keywords = [
                    "anulacion", "anulado", "suspension", "suspendid", "desiert",
                    "valoracion final", "resolucion definitiva", "resolucion final",
                    "adjudicacion", "finalizad", "cerrad", "cancelad",
                    "lista admitidos", "admitidos provisional", "admitidos definitiva",
                    "lista aprobados", "examen", "prueba", "psicotecnica",
                    "entrevista", "baremacion", "calificacion", "notas",
                ]
                if any(kw in docs_norm for kw in closed_or_past_keywords):
                    continue

                # Intentar leer fecha límite real del PDF "Comunicado Fecha Fin de Solicitudes" o Bases
                fin_date = None
                for doc_title, doc_url in pdf_links:
                    dt_norm = normalize_text(doc_title)
                    if any(k in dt_norm for k in ["fecha fin", "fin de solicitudes", "ampliacion", "plazo"]):
                        _, pdf_txt = extract_pdf_text(doc_url)
                        fin_date = extract_deadline_from_text(pdf_txt)
                        if fin_date:
                            break

                if fin_date and fin_date < today:
                    continue

                # Extraer fechas de publicación de los documentos de la ficha (ej. (14/10/2026))
                doc_dates = [
                    d for txt, _ in pdf_links
                    for raw_d in re.findall(r"\d{1,2}/\d{1,2}/\d{4}", txt)
                    if (d := parse_es_date(raw_d)) is not None
                ]
                pub_date = min(doc_dates) if doc_dates else None
                latest_doc_date = max(doc_dates) if doc_dates else None

                # Si no pudimos confirmar fecha_fin explícita y el último documento tiene más de 25 días, plazo expirado
                if not fin_date and latest_doc_date and (today - latest_doc_date).days > 25:
                    continue

                is_bolsa = "bolsa" in normalize_text(href)
                plazo_str = (
                    f"Hasta {fin_date.strftime('%d/%m/%Y')}"
                    if fin_date
                    else f"Publicado {pub_date.strftime('%d/%m/%Y')} (Ver bases)" if pub_date else "Plazo abierto (Ver bases)"
                )
                ofertas[oid] = {
                    "id": oid,
                    "organismo": "Autoridad Portuaria de Valencia",
                    "categoria": "Empresas Públicas",
                    "fuente": "Valenciaport Empleo",
                    "fuente_url": url,
                    "titulo": titulo,
                    "descripcion": "Proceso selectivo con inscripción abierta en la Autoridad Portuaria de Valencia (Puertos de Valencia, Sagunto y Gandía).",
                    "nivel": infer_level(titulo),
                    "tipo": "Personal Laboral Fijo + Bolsa" if is_bolsa else "Personal Laboral Fijo",
                    "ubicacion": "Puerto de Valencia / Sagunto / Gandía",
                    "fecha_publicacion": pub_date.isoformat() if pub_date else None,
                    "fecha_fin": fin_date.isoformat() if fin_date else None,
                    "plazo": plazo_str,
                    "estado": "open",
                    "valenciano": "Valorado como mérito",
                    "ingles": "Inglés B2 (Habitual en Valenciaport)",
                    "match_score": compute_match_score(titulo, href, "Valenciaport"),
                    "url": href,
                }
    except Exception as e:
        print(f"⚠️ Error consultando Valenciaport: {e}")

    return list(ofertas.values()), {
        "nombre": "Autoridad Portuaria de Valencia (Valenciaport)",
        "url": url,
        "estado": "ok" if ok else "error",
        "encontradas": len(ofertas),
    }


# ==============================================================================
# 6. RED ELÉCTRICA / REDEIA (talento.carrerasenred.com)
# ==============================================================================
def fetch_redeia():
    url = "https://talento.carrerasenred.com/search/?createNewAlert=false&q=&locationsearch=Valencia"
    ofertas = {}
    ok = False
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        if r.status_code == 200:
            ok = True
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "/job/" not in href:
                    continue
                full_url = urljoin("https://talento.carrerasenred.com", href)
                titulo = a.get_text(" ", strip=True)
                if not titulo or len(titulo) < 5:
                    continue
                oid = make_id("redeia", full_url)
                if oid in ofertas:
                    continue

                if not is_relevant_profile(titulo, href):
                    continue

                # Verificar que la vacante existe y acepta candidaturas en vivo
                try:
                    rd = requests.get(full_url, headers=HEADERS, timeout=15, allow_redirects=True)
                    if rd.status_code != 200 or "/job/" not in rd.url:
                        continue
                    dnorm = normalize_text(BeautifulSoup(rd.text, "html.parser").get_text(" ", strip=True))
                    if any(k in dnorm for k in ["ya no esta disponible", "no longer available", "oferta cerrada", "puesto cubierto", "expired"]):
                        continue
                    if not any(k in dnorm for k in ["enviar candidatura", "inscribirse", "apply now"]):
                        continue
                except Exception:
                    continue

                row = a.find_parent("tr")
                loc_el = row.find("span", class_="jobLocation") if row else None
                ubicacion = loc_el.get_text(" ", strip=True) if loc_el else "Valencia (Delegación Levante)"

                ofertas[oid] = {
                    "id": oid,
                    "organismo": "Red Eléctrica (Redeia)",
                    "categoria": "Empresas Públicas",
                    "fuente": "Portal de Talento Redeia",
                    "fuente_url": url,
                    "titulo": titulo,
                    "descripcion": f"Vacante activa publicada en el portal oficial de Redeia para {ubicacion}.",
                    "nivel": infer_level(titulo),
                    "tipo": "Personal Laboral Fijo (Selección Competitiva)",
                    "ubicacion": ubicacion,
                    "fecha_publicacion": None,
                    "fecha_fin": None,
                    "plazo": "Vacante abierta en Redeia",
                    "estado": "open",
                    "valenciano": "No necesario (Empresa estatal)",
                    "ingles": "Inglés B1/B2 (Valorado/Requerido)",
                    "match_score": compute_match_score(titulo, ubicacion, "Redeia Subestaciones"),
                    "url": full_url,
                }
    except Exception as e:
        print(f"⚠️ Error consultando Redeia: {e}")

    return list(ofertas.values()), {
        "nombre": "Red Eléctrica - Redeia (Delegación Valencia)",
        "url": url,
        "estado": "ok" if ok else "error",
        "encontradas": len(ofertas),
    }


# ==============================================================================
# 7. EGEVASA (Ciclo del Agua - Diputación de Valencia)
# ==============================================================================
def fetch_egevasa(max_age_days=45):
    url = "https://www.egevasa.es/Empresa/Con%C3%B3cenos/Recursos-humanos/Ofertas-empleo/"
    ofertas = {}
    ok = False
    today = datetime.now().date()
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        if r.status_code == 200:
            ok = True
            soup = BeautifulSoup(r.text, "html.parser")

            # Localizar estrictamente la sección "Activas" e ignorar "Finalizadas"
            active_links = []
            for h in soup.find_all(["h2", "h3", "h4"]):
                htxt = normalize_text(h.get_text(" ", strip=True))
                if htxt in ["activas", "ofertas activas"]:
                    sib = h.find_next_sibling()
                    while sib:
                        if sib.name in ["h1", "h2", "h3", "h4"]:
                            break
                        if "finalizadas" in normalize_text(sib.get_text(" ", strip=True))[:40]:
                            break
                        for a in sib.find_all("a", href=True):
                            if ".pdf" in a["href"].lower() and "recursos humanos" in a["href"].lower():
                                active_links.append(a)
                        sib = sib.find_next_sibling()
                    break

            for a in active_links:
                href = a["href"]
                titulo = a.get_text(" ", strip=True)
                pub_date = parse_es_date(titulo)
                if is_excluded(titulo):
                    continue

                # En EGEVASA casi todas las ofertas de EDAR / Planta encajan con mantenimiento/operación/electromecánica
                if not (is_relevant_profile(titulo, href) or any(k in normalize_text(titulo + href) for k in ["edar", "planta", "operari", "electromecan", "tecnic", "spr-"])):
                    continue

                full_url = urljoin("https://www.egevasa.es", quote(href, safe="/:?=&%"))
                oid = make_id("egevasa", href)
                if oid in ofertas:
                    continue

                # Verificar PDF real (HTTP 200) y leer fecha final de inscripción exacta del documento
                pdf_ok, pdf_txt = extract_pdf_text(full_url)
                if not pdf_ok:
                    continue

                fin_date = extract_deadline_from_text(pdf_txt)
                if fin_date and fin_date < today:
                    continue
                if not fin_date and pub_date and (today - pub_date).days > max_age_days:
                    continue

                # Extraer detalles del puesto si constan en el PDF
                tipo_contrato = "Personal Laboral (Proceso Selectivo)"
                m_tipo = re.search(r"Tipo\s+de\s+contrato\s*:\s*([^\n]+)", pdf_txt, re.I)
                m_jorn = re.search(r"Jornada\s*:\s*([^\n]+)", pdf_txt, re.I)
                if m_tipo:
                    tipo_str = m_tipo.group(1).strip()
                    jorn_str = f" · Jornada {m_jorn.group(1).strip()}" if m_jorn else ""
                    tipo_contrato = f"Contrato {tipo_str}{jorn_str}"

                plazo_str = (
                    f"Hasta {fin_date.strftime('%d/%m/%Y')}"
                    if fin_date
                    else (f"Publicado {pub_date.strftime('%d/%m/%Y')} (Activa)" if pub_date else "Activa en portal EGEVASA")
                )

                ofertas[oid] = {
                    "id": oid,
                    "organismo": "EGEVASA (Diputación de Valencia)",
                    "categoria": "Empresas Públicas",
                    "fuente": "Portal Empleo EGEVASA",
                    "fuente_url": url,
                    "titulo": f"Oferta Planta / EDAR: {titulo}",
                    "descripcion": "Oferta activa en instalaciones de tratamiento de aguas (EDAR / plantas) de EGEVASA en la provincia de Valencia. Revisar requisitos técnicos y código LABORA/SERVEF en el PDF oficial.",
                    "nivel": infer_level(f"{titulo} {href} {pdf_txt[:300]}"),
                    "tipo": tipo_contrato,
                    "ubicacion": "Provincia de Valencia",
                    "fecha_publicacion": pub_date.isoformat() if pub_date else None,
                    "fecha_fin": fin_date.isoformat() if fin_date else None,
                    "plazo": plazo_str,
                    "estado": "open",
                    "valenciano": "B2 / C1 (Valorado)",
                    "ingles": "No obligatorio",
                    "match_score": compute_match_score(titulo, href, "EGEVASA"),
                    "url": full_url,
                }
    except Exception as e:
        print(f"⚠️ Error consultando EGEVASA: {e}")

    return list(ofertas.values()), {
        "nombre": "EGEVASA (Agua y EDAR - Provincia de Valencia)",
        "url": url,
        "estado": "ok" if ok else "error",
        "encontradas": len(ofertas),
    }


# ==============================================================================
# 8. AENA EMPLEO PÚBLICO (empleo.aena.es/empleo/PFSrv?accion=inicio)
# ==============================================================================
def fetch_aena():
    url = "https://empleo.aena.es/empleo/PFSrv?accion=inicio"
    ofertas = {}
    ok = False
    today = datetime.now().date()
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        if r.status_code == 200:
            ok = True
            r.encoding = "iso-8859-1"
            soup = BeautifulSoup(r.text, "html.parser")
            for box in soup.find_all("div", class_="th"):
                h3 = box.find("h3")
                if not h3:
                    continue
                titulo = h3.get_text(" ", strip=True)
                if is_excluded(titulo):
                    continue
                if not (is_relevant_profile(titulo) or any(k in normalize_text(titulo) for k in ["titulados", "universitarios", "niveles_ab", "niveles ab", "mantenimiento", "seleccion externa"])):
                    continue

                raw_text = box.get_text(" ", strip=True)
                m_ini = re.search(r"Fecha\s+inicio\s+inscripci[oó]n\s*:\s*(\d{1,2}/\d{1,2}/\d{4})", raw_text, re.I)
                m_fin = re.search(r"Fecha\s+fin\s+inscripci[oó]n\s*:\s*(\d{1,2}/\d{1,2}/\d{4})", raw_text, re.I)
                inicio_str = m_ini.group(1) if m_ini else None
                fin_str = m_fin.group(1) if m_fin else None
                fin_date = parse_es_date(fin_str)
                inicio_date = parse_es_date(inicio_str)

                # Mostrar únicamente convocatorias con plazo de inscripción realmente abierto
                if fin_date and fin_date < today:
                    continue

                estado = "open"
                plazo = f"Abierto hasta {fin_str}" if fin_str else "Plazo abierto en AENA"

                oid = make_id("aena", f"{titulo}-{inicio_str}")
                if oid in ofertas:
                    continue

                ofertas[oid] = {
                    "id": oid,
                    "organismo": "AENA (Aeropuertos / Manises)",
                    "categoria": "Estatales",
                    "fuente": "Portal Oficial Empleo AENA",
                    "fuente_url": url,
                    "titulo": titulo,
                    "descripcion": f"Convocatoria oficial publicada en el portal de empleo de AENA. Inscripción: {inicio_str or 'N/D'} a {fin_str or 'N/D'}.",
                    "nivel": infer_level(titulo),
                    "tipo": "Personal Laboral Fijo / Bolsa AENA",
                    "ubicacion": "Red de Aeropuertos (incl. Valencia-Manises)",
                    "fecha_publicacion": inicio_date.isoformat() if inicio_date else None,
                    "fecha_fin": fin_date.isoformat() if fin_date else None,
                    "plazo": plazo,
                    "estado": estado,
                    "valenciano": "No requerido",
                    "ingles": "Inglés B2 (Prueba eliminatoria habitual)",
                    "match_score": compute_match_score(titulo, "aena mantenimiento aeropuerto ingenieria"),
                    "url": url,
                }
    except Exception as e:
        print(f"⚠️ Error consultando AENA: {e}")

    return list(ofertas.values()), {
        "nombre": "AENA Empleo Público (Aeropuerto de Valencia-Manises)",
        "url": url,
        "estado": "ok" if ok else "error",
        "encontradas": len(ofertas),
    }


def cargar_historico():
    if os.path.exists(HISTORICO_FILE):
        try:
            with open(HISTORICO_FILE, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()


def guardar_historico(historico_set):
    with open(HISTORICO_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(list(historico_set)), f, ensure_ascii=False, indent=2)


def cargar_ofertas_previas():
    """Carga el mapa {id: oferta} de la ejecución anterior para detectar cambios."""
    if os.path.exists(OFERTAS_FILE):
        try:
            with open(OFERTAS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                return {o["id"]: o for o in data.get("ofertas", []) if "id" in o}
        except Exception:
            return {}
    return {}


def guardar_ofertas_json(ofertas, fuentes):
    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total_ofertas": len(ofertas),
        "fuentes": fuentes,
        "ofertas": ofertas,
    }
    with open(OFERTAS_FILE, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def detectar_cambios(prev, actual):
    """Devuelve lista de descripciones de cambios relevantes en una oferta existente."""
    cambios = []
    if prev.get("estado") != actual.get("estado"):
        cambios.append(f"Estado: {prev.get('estado')} → {actual.get('estado')}")
    if prev.get("plazo") != actual.get("plazo"):
        cambios.append(f"Plazo: {prev.get('plazo')} → {actual.get('plazo')}")
    if prev.get("fecha_fin") != actual.get("fecha_fin"):
        cambios.append(f"Fecha fin: {prev.get('fecha_fin') or 'N/D'} → {actual.get('fecha_fin') or 'N/D'}")
    if prev.get("titulo") != actual.get("titulo"):
        cambios.append("Título actualizado")
    return cambios


def ejecutar_monitoreo():
    print("🚀 Iniciando rastreo REAL en portales oficiales de empleo público (Valencia)...")
    vistas = cargar_historico()
    ofertas_previas = cargar_ofertas_previas()

    extractores = [
        fetch_pag_oficial,
        fetch_boe_api,
        fetch_emt_valencia,
        fetch_fgv,
        fetch_valenciaport,
        fetch_redeia,
        fetch_egevasa,
        fetch_aena,
    ]

    todas_las_ofertas = []
    fuentes_resumen = []

    for fn in extractores:
        ofertas_fuente, meta = fn()
        print(f"  • {meta['nombre']}: [{meta['estado'].upper()}] {meta['encontradas']} ofertas relevantes")
        todas_las_ofertas.extend(ofertas_fuente)
        fuentes_resumen.append(meta)

    # Deduplicar por ID y ordenar: primero abiertas, luego por match_score descendente
    estado_orden = {"open": 0, "bolsa": 1, "process": 2, "closed": 3}
    unicas = {}
    for of in todas_las_ofertas:
        unicas[of["id"]] = of

    lista_final = sorted(
        unicas.values(),
        key=lambda x: (estado_orden.get(x.get("estado", "open"), 9), -x.get("match_score", 0)),
    )

    # Detectar nuevas convocatorias y cambios respecto a la ejecución anterior
    nuevas_ofertas = []
    ofertas_cambiadas = []
    for of in lista_final:
        oid = of["id"]
        if oid not in vistas:
            nuevas_ofertas.append(of)
            vistas.add(oid)
        elif oid in ofertas_previas:
            cambios = detectar_cambios(ofertas_previas[oid], of)
            if cambios:
                of_con_cambios = dict(of)
                of_con_cambios["cambios"] = cambios
                ofertas_cambiadas.append(of_con_cambios)

    # Guardar ofertas.json e histórico vistas.json
    guardar_ofertas_json(lista_final, fuentes_resumen)
    guardar_historico(vistas)

    print(f"\n📊 Total de convocatorias reales activas guardadas en ofertas.json: {len(lista_final)}")
    print(f"✨ Nuevas ofertas detectadas: {len(nuevas_ofertas)}")
    print(f"🔄 Cambios detectados en ofertas existentes: {len(ofertas_cambiadas)}")

    # Notificar por Telegram / Email SOLO si hay convocatorias nuevas o cambios
    if nuevas_ofertas or ofertas_cambiadas:
        enviar_notificaciones(nuevas_ofertas, ofertas_cambiadas)
    else:
        print("✅ Sin convocatorias nuevas ni cambios. No se envía notificación a Telegram.")


if __name__ == "__main__":
    ejecutar_monitoreo()
