"""Envío de correo por SMTP cifrado (Gmail, Hotmail/Outlook u otro proveedor)."""
import smtplib
import ssl
from email.message import EmailMessage

PROVIDERS = {
    "gmail": ("smtp.gmail.com", 587),
    "hotmail": ("smtp-mail.outlook.com", 587),
}


class MailError(Exception):
    """Error con un mensaje apto para mostrar al usuario."""


def server_for(settings):
    provider = settings.get("smtp_provider")
    if provider in PROVIDERS:
        return PROVIDERS[provider]
    return settings.get("smtp_host", ""), int(settings.get("smtp_port") or 587)


def is_configured(settings) -> bool:
    return bool(server_for(settings)[0] and settings.get("smtp_username") and settings.get("smtp_password"))


def send_mail(settings, subject, body, timeout=15) -> None:
    if not is_configured(settings):
        raise MailError("La cuenta de correo no está configurada.")
    host, port = server_for(settings)
    username = settings["smtp_username"]
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = username
    message["To"] = settings.get("smtp_recipient") or username
    message.set_content(body)
    context = ssl.create_default_context()
    try:
        if port == 465:
            connection = smtplib.SMTP_SSL(host, port, timeout=timeout, context=context)
        else:
            connection = smtplib.SMTP(host, port, timeout=timeout)
        with connection as smtp:
            if port != 465:
                smtp.starttls(context=context)
            smtp.login(username, settings["smtp_password"])
            smtp.send_message(message)
    except smtplib.SMTPAuthenticationError as exc:
        detail = exc.smtp_error.decode("utf-8", "replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
        hint = {
            "gmail": "Gmail exige una «contraseña de aplicación» (requiere la verificación en dos pasos); "
                     "la contraseña normal no sirve.",
            "hotmail": "Microsoft puede rechazar el acceso con contraseña en cuentas Hotmail/Outlook. Prueba con "
                       "una contraseña de aplicación; si sigue fallando, usa una cuenta de Gmail.",
        }.get(settings.get("smtp_provider"), "Revisa el usuario y la contraseña.")
        raise MailError(f"El servidor de correo rechazó el acceso. {hint} (Respuesta: {detail[:200]})") from exc
    except (smtplib.SMTPException, OSError, ValueError) as exc:
        raise MailError(f"No se pudo enviar el correo: {str(exc)[:200]}") from exc
