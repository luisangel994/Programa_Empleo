# -*- coding: utf-8 -*-
"""
Módulo de Notificaciones por Email SMTP y Telegram
Lee las credenciales de forma segura desde variables de entorno (GitHub Secrets / entorno local).
"""

import os
import sys
import smtplib
import requests
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

DASHBOARD_URL = "https://luisangel994.github.io/Programa_Empleo/"


def generar_html_email(nuevas_ofertas):
    """Genera una plantilla HTML moderna para el informe por correo electrónico."""
    filas_html = ""
    for oferta in nuevas_ofertas:
        organismo = oferta.get("organismo", "Organismo Público")
        titulo = oferta.get("titulo", "Sin título")
        nivel = oferta.get("nivel", "Técnico / Laboral")
        url = oferta.get("url", DASHBOARD_URL)
        plazo = oferta.get("plazo", "Plazo Abierto")
        ubicacion = oferta.get("ubicacion", "Valencia")

        filas_html += f"""
        <div style="background-color: #0f172a; border: 1px solid rgba(255,255,255,0.1); border-radius: 12px; padding: 20px; margin-bottom: 16px; color: #f8fafc;">
            <div style="margin-bottom: 10px;">
                <span style="background-color: rgba(0,242,254,0.15); color: #00f2fe; border: 1px solid rgba(0,242,254,0.3); padding: 4px 10px; border-radius: 6px; font-size: 12px; font-weight: bold; text-transform: uppercase;">
                    {organismo}
                </span>
                <span style="color: #94a3b8; font-size: 13px; margin-left: 10px;">📅 {plazo}</span>
            </div>
            <h3 style="margin: 0 0 10px 0; font-size: 18px; color: #ffffff;">{titulo}</h3>
            <p style="margin: 0 0 14px 0; color: #94a3b8; font-size: 14px;"><strong>Nivel/Grupo:</strong> {nivel} | 📍 {ubicacion}</p>
            <a href="{url}" target="_blank" style="display: inline-block; background: linear-gradient(135deg, #00f2fe 0%, #4facfe 100%); color: #040d1a; padding: 8px 16px; border-radius: 8px; font-weight: bold; text-decoration: none; font-size: 14px;">
                Ver Convocatoria Oficial 🔗
            </a>
        </div>
        """

    return f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"></head>
    <body style="font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; background-color: #080c14; color: #f8fafc; padding: 30px; margin: 0;">
        <div style="max-width: 650px; margin: 0 auto; background-color: #0f172a; border-radius: 16px; border: 1px solid rgba(255,255,255,0.08); overflow: hidden;">
            <div style="background: linear-gradient(135deg, #00f2fe 0%, #6366f1 100%); padding: 30px; text-align: center; color: #ffffff;">
                <h1 style="margin: 0; font-size: 24px; font-weight: 800;">⚡ Valencia Tech Ops</h1>
                <p style="margin: 6px 0 0 0; font-size: 14px;">Nuevas Convocatorias Reales Detectadas</p>
            </div>
            <div style="padding: 24px;">
                <p style="font-size: 15px; color: #cbd5e1; margin-bottom: 20px;">
                    Se han detectado <strong>{len(nuevas_ofertas)} nuevas oportunidades reales</strong> para tu perfil de Ingeniería Electrónica Industrial y Automatización:
                </p>
                {filas_html}
                <div style="text-align: center; margin-top: 24px;">
                    <a href="{DASHBOARD_URL}" style="color: #38bdf8; font-weight: bold; text-decoration: none;">🌐 Abrir Panel Web Interactivo</a>
                </div>
            </div>
        </div>
    </body>
    </html>
    """


def _escape_html(text):
    return (
        str(text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def enviar_telegram(nuevas_ofertas):
    """Envía una alerta estructurada por Telegram (formato HTML seguro para evitar errores con guiones bajos)."""
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    if not bot_token or not chat_id:
        print("⚠️ TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID no están configurados en las variables de entorno.")
        return False

    # Limitar a 10 ofertas por mensaje para no exceder el límite de 4096 caracteres de Telegram
    mostrar = nuevas_ofertas[:10]
    restantes = len(nuevas_ofertas) - len(mostrar)

    lineas = [f"⚡ <b>VALENCIA TECH OPS - {len(nuevas_ofertas)} NUEVAS PLAZAS REALES</b>\n"]
    for of in mostrar:
        org = _escape_html(of.get("organismo", "Organismo"))
        tit = _escape_html(of.get("titulo", "Plaza"))
        plazo = _escape_html(of.get("plazo", "Plazo abierto"))
        url = of.get("url", DASHBOARD_URL)
        lineas.append(f"🏛️ <b>{org}</b>\n📋 {tit}\n📅 {plazo}\n🔗 <a href=\"{url}\">Ver convocatoria oficial</a>\n")

    if restantes > 0:
        lineas.append(f"<i>...y {restantes} convocatoria(s) más disponibles en el panel web.</i>\n")

    lineas.append(f"📱 <b>Dashboard Completo:</b>\n🌐 <a href=\"{DASHBOARD_URL}\">Abrir Panel Web en el Móvil</a>")
    texto = "\n".join(lineas)

    try:
        url_api = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        resp = requests.post(
            url_api,
            json={
                "chat_id": chat_id,
                "text": texto,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
            timeout=15,
        )
        if resp.status_code == 200:
            print("📱 Notificación enviada con éxito a Telegram.")
            return True
        print(f"⚠️ Error enviando a Telegram: {resp.text}")
        return False
    except Exception as e:
        print(f"❌ Error al conectar con Telegram API: {e}")
        return False


def enviar_telegram_confirmacion(total_vigentes, fuentes=None):
    """Envía un mensaje de confirmación de ejecución cuando no hay ofertas nuevas."""
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    if not bot_token or not chat_id:
        print("⚠️ TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID no están configurados en las variables de entorno.")
        return False

    fuentes_ok = sum(1 for f in (fuentes or []) if f.get("estado") == "ok")
    total_fuentes = len(fuentes or [])
    fuentes_line = f"🌐 Fuentes oficiales revisadas: <b>{fuentes_ok}/{total_fuentes}</b>\n" if total_fuentes else ""

    texto = (
        f"✅ <b>VALENCIA TECH OPS - REVISIÓN DIARIA COMPLETADA</b>\n\n"
        f"{fuentes_line}"
        f"📊 Convocatorias activas en seguimiento: <b>{total_vigentes} plazas reales</b>\n"
        f"🔍 <b>Estado:</b> Sin novedades nuevas desde la última revisión.\n\n"
        f"📱 <b>Acceso al Dashboard Completo:</b>\n"
        f"🌐 <a href=\"{DASHBOARD_URL}\">Abrir Panel Web Interactivo en el Móvil</a>"
    )

    try:
        url_api = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        resp = requests.post(
            url_api,
            json={
                "chat_id": chat_id,
                "text": texto,
                "parse_mode": "HTML",
                "disable_web_page_preview": True,
            },
            timeout=15,
        )
        if resp.status_code == 200:
            print("📱 Mensaje de confirmación de estado enviado a Telegram.")
            return True
        print(f"⚠️ Error enviando estado a Telegram: {resp.text}")
        return False
    except Exception as e:
        print(f"⚠️ Error enviando estado a Telegram: {e}")
        return False


def enviar_notificaciones(nuevas_ofertas):
    """Envía notificaciones por Telegram y Email SMTP."""
    if not nuevas_ofertas:
        print("ℹ️ No hay nuevas ofertas para notificar hoy.")
        return

    enviar_telegram(nuevas_ofertas)

    remitente = os.environ.get("EMAIL_REMITENTE")
    password = os.environ.get("EMAIL_PASSWORD")
    destinatario = os.environ.get("EMAIL_DESTINO", remitente)

    if not remitente or not password or not destinatario:
        return

    try:
        msg = MIMEMultipart()
        msg["Subject"] = f"⚡ Alerta Empleo Público Valencia ({len(nuevas_ofertas)} nuevas plazas)"
        msg["From"] = remitente
        msg["To"] = destinatario

        html_content = generar_html_email(nuevas_ofertas)
        msg.attach(MIMEText(html_content, "html", "utf-8"))

        with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
            server.login(remitente, password)
            server.sendmail(remitente, destinatario, msg.as_string())

        print(f"📧 Correo enviado con éxito a {destinatario}.")
    except Exception as e:
        print(f"❌ Error al enviar el correo SMTP: {e}")
