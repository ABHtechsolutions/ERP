"""Shared SMTP configuration for account invitations and password recovery."""

import logging
import os
import smtplib
import ssl
from collections.abc import Mapping
from dataclasses import dataclass
from email.errors import HeaderParseError
from email.headerregistry import Address
from email.message import EmailMessage
from urllib.parse import urlsplit


logger = logging.getLogger(__name__)


def valid_https_url(value: str) -> bool:
    try:
        url = urlsplit(value)
        return bool(url.scheme == "https" and url.hostname and not (url.username or url.password or url.fragment)
                    and not any(char.isspace() or ord(char) < 32 for char in value)
                    and (url.port is None or 1 <= url.port <= 65535))
    except ValueError:
        return False


def mailbox(value: str) -> Address:
    address = Address(addr_spec=value)
    if not address.username or not address.domain:
        raise ValueError("A single mailbox address is required")
    return address


@dataclass(frozen=True, repr=False)
class SmtpSettings:
    host: str
    port: int
    sender: Address
    username: str
    password: str


def settings_for(channel: str, settings: Mapping[str, str]) -> SmtpSettings:
    prefix = "PORTAL_" + channel + "_"
    host = settings.get(prefix + "SMTP_HOST", "")
    if not host or any(char.isspace() for char in host):
        raise ValueError(prefix + "SMTP_HOST must contain one hostname")
    try:
        port = int(settings.get(prefix + "SMTP_PORT", "465"))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise ValueError(prefix + "SMTP_PORT must be a valid implicit TLS port") from None
    try:
        sender = mailbox(settings.get(prefix + "FROM", ""))
    except (ValueError, HeaderParseError, IndexError):
        raise ValueError(prefix + "FROM must contain one mailbox address") from None
    user = settings.get(prefix + "SMTP_USER", "")
    password = settings.get(prefix + "SMTP_PASSWORD", "")
    if bool(user) != bool(password):
        raise ValueError(prefix + "SMTP_USER and SMTP_PASSWORD must be configured together")
    return SmtpSettings(host, port, sender, user, password)


def deliver(channel: str, settings: SmtpSettings, destination: str, subject: str, content: str,
            *, message_id: str | None = None) -> bool:
    try:
        message = EmailMessage()
        message["From"] = settings.sender
        message["To"] = mailbox(destination)
        message["Subject"] = subject
        if message_id is not None:
            message["Message-ID"] = message_id
        message.set_content(content)
        with smtplib.SMTP_SSL(settings.host, settings.port, timeout=5, context=ssl.create_default_context()) as server:
            if settings.username:
                server.login(settings.username, settings.password)
            refused = server.send_message(message)
        if refused:
            logger.warning("Portal SMTP delivery refused for %s", channel)
            return False
        return True
    except (OSError, ValueError, HeaderParseError, IndexError):
        logger.warning("Portal SMTP delivery failed for %s", channel)
        return False


def configured(channel: str) -> SmtpSettings:
    return settings_for(channel, os.environ)
