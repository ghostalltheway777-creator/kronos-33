"""
Kronos web push — notifikationer til mobilen selv når appen er lukket.
VAPID-nøgler genereres lokalt og gemmes i vapid.json (kun denne maskine).
"""
import json
from pathlib import Path

VAPID_FILE = Path(__file__).parent.parent / "vapid.json"
SUBS_FILE = Path(__file__).parent.parent / "push_subs.json"


def _vapid() -> dict:
    if VAPID_FILE.exists():
        return json.loads(VAPID_FILE.read_text(encoding="utf-8"))
    # Generér nøglepar første gang
    import base64
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization
    key = ec.generate_private_key(ec.SECP256R1())
    priv = key.private_numbers().private_value.to_bytes(32, "big")
    pub = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    data = {
        "private": base64.urlsafe_b64encode(priv).decode().rstrip("="),
        "public": base64.urlsafe_b64encode(pub).decode().rstrip("="),
    }
    VAPID_FILE.write_text(json.dumps(data), encoding="utf-8")
    return data


def public_key() -> str:
    return _vapid()["public"]


def _load_subs() -> list[dict]:
    if SUBS_FILE.exists():
        try:
            return json.loads(SUBS_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def _save_subs(subs: list[dict]):
    SUBS_FILE.write_text(json.dumps(subs), encoding="utf-8")


def subscribe(subscription: dict):
    subs = _load_subs()
    endpoint = subscription.get("endpoint", "")
    subs = [s for s in subs if s.get("endpoint") != endpoint]
    subs.append(subscription)
    _save_subs(subs)


def send_all(title: str, body: str):
    """Send push til alle tilmeldte enheder. Døde subscriptions ryddes op."""
    try:
        from pywebpush import webpush, WebPushException
    except ImportError:
        return
    vapid = _vapid()
    subs = _load_subs()
    alive = []
    for sub in subs:
        try:
            webpush(
                subscription_info=sub,
                data=json.dumps({"title": title, "body": body}),
                vapid_private_key=vapid["private"],
                vapid_claims={"sub": "mailto:kronos@localhost"},
            )
            alive.append(sub)
        except WebPushException:
            pass  # udløbet/afmeldt enhed — fjernes
        except Exception:
            alive.append(sub)  # midlertidig fejl — behold
    if len(alive) != len(subs):
        _save_subs(alive)
