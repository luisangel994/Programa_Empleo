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


def parse_es_date(date_str):
    """Convierte DD/MM/YYYY a objeto date o None."""
    if not date_str:
        return None
    m = re.search(r"(\d{2})/(\d{2})/(\d{4})", str(date_str))
    if not m:
        return None
    try:
        return datetime(int(m.group(3)), int(m.group(2)), int(m.group(1))).date()
    except ValueError:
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
                                    "fecha_fin": None,
                                    "plazo": f"Publicado BOE {day.strftime('%d/%m/%Y')}",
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

    for path in ["", "bolsas-empleo"]:
        try:
            r = requests.get(urljoin(base_url, path), headers=HEADERS, timeout=15)
            if r.status_code != 200:
                continue
            ok = True
            r.encoding = "utf-8"
            soup = BeautifulSoup(r.text, "html.parser")
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if "/anuncios/" not in href:
                    continue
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

                vac_match = re.search(r"\((\d+\s+VACANTES?)\)", card_text, re.I)
                vac_str = vac_match.group(1).lower() if vac_match else "Convocatoria activa"
                is_bolsa = "bolsa" in path or "bolsa" in normalize_text(titulo)

                ofertas[slug] = {
                    "id": f"emt-{slug}",
                    "organismo": "EMT Valencia",
                    "categoria": "Empresas Públicas",
                    "fuente": "Portal Selección EMT Valencia (Adecco)",
                    "fuente_url": base_url,
                    "titulo": titulo.capitalize() if titulo.isupper() else titulo,
                    "descripcion": f"Proceso selectivo activo en EMT València ({vac_str}). Consulta las bases completas y plazo de solicitud en el portal oficial.",
                    "nivel": infer_level(titulo),
                    "tipo": "Bolsa de Empleo" if is_bolsa else "Personal Laboral Fijo (Estructural)",
                    "ubicacion": "Valencia Capital",
                    "fecha_publicacion": None,
                    "fecha_fin": None,
                    "plazo": "Convocatoria activa en portal EMT",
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
                is_bolsa = "bolsa" in normalize_text(titulo)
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
                    "fecha_publicacion": None,
                    "fecha_fin": None,
                    "plazo": "Convocatoria en proceso en FGV",
                    "estado": "bolsa" if is_bolsa else "process",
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
                if any(x in normalize_text(titulo) for x in ["correccion de errores", "adecuacion de tramites"]):
                    continue
                if not is_relevant_profile(titulo, href):
                    continue

                oid = make_id("vp", href)
                if oid in ofertas:
                    continue
                is_bolsa = "bolsa" in normalize_text(href)
                ofertas[oid] = {
                    "id": oid,
                    "organismo": "Autoridad Portuaria de Valencia",
                    "categoria": "Empresas Públicas",
                    "fuente": "Valenciaport Empleo",
                    "fuente_url": url,
                    "titulo": titulo,
                    "descripcion": f"Proceso selectivo activo en la Autoridad Portuaria de Valencia (Puertos de Valencia, Sagunto y Gandía).",
                    "nivel": infer_level(titulo),
                    "tipo": "Personal Laboral Fijo + Bolsa" if is_bolsa else "Personal Laboral Fijo",
                    "ubicacion": "Puerto de Valencia / Sagunto / Gandía",
                    "fecha_publicacion": None,
                    "fecha_fin": None,
                    "plazo": "En curso (Ver bases Valenciaport)",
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
            for a in soup.find_all("a", href=True):
                href = a["href"]
                if ".pdf" not in href.lower() or "recursos humanos" not in href.lower():
                    continue
                titulo = a.get_text(" ", strip=True)
                pub_date = parse_es_date(titulo)
                if not pub_date or (today - pub_date).days > max_age_days:
                    continue
                if is_excluded(titulo):
                    continue

                # En EGEVASA casi todas las ofertas de EDAR / Planta encajan con mantenimiento/operación/electromecánica
                if not (is_relevant_profile(titulo, href) or any(k in normalize_text(titulo + href) for k in ["edar", "planta", "operari", "electromecan", "tecnic", "spr-"])):
                    continue

                full_url = urljoin("https://www.egevasa.es", quote(href, safe="/:?=&%"))
                oid = make_id("egevasa", href)
                if oid in ofertas:
                    continue

                ofertas[oid] = {
                    "id": oid,
                    "organismo": "EGEVASA (Diputación de Valencia)",
                    "categoria": "Empresas Públicas",
                    "fuente": "Portal Empleo EGEVASA",
                    "fuente_url": url,
                    "titulo": f"Oferta Planta / EDAR: {titulo}",
                    "descripcion": "Oferta reciente en instalaciones de tratamiento de aguas (EDAR / plantas) de EGEVASA en la provincia de Valencia. Revisar requisitos técnicos en el PDF oficial.",
                    "nivel": infer_level(f"{titulo} {href}"),
                    "tipo": "Personal Laboral (Proceso Selectivo)",
                    "ubicacion": "Provincia de Valencia",
                    "fecha_publicacion": pub_date.isoformat(),
                    "fecha_fin": None,
                    "plazo": f"Publicado {pub_date.strftime('%d/%m/%Y')} (Reciente)",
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
                dates = re.findall(r"\d{2}/\d{2}/\d{4}", raw_text)
                inicio_str = dates[0] if len(dates) >= 1 else None
                fin_str = dates[1] if len(dates) >= 2 else None
                fin_date = parse_es_date(fin_str)
                inicio_date = parse_es_date(inicio_str)

                # Omitir convocatorias de hace más de 1 año si ya cerró el plazo
                if fin_date and fin_date < today:
                    if (today - fin_date).days > 240:
                        continue
                    estado = "process"
                    plazo = f"En selección (Inscripción cerró {fin_str})"
                else:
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
