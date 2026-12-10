#!/usr/bin/env python3
"""
UCM SSH Pull - one-file SSH certificate client for Linux and Termux.

Commands:
  setup   Configure UCM and create a local SSH key
  run     Issue or renew the SSH certificate when needed
  status  Show local certificate status
  watch   Check periodically and renew before expiry

Only Python's standard library and OpenSSH's ssh-keygen are required.
The private key is generated and kept on this device. Only its public key
is sent to UCM.
"""

import argparse
import datetime as dt
import getpass
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

APP_DIR = Path.home() / ".ucm-ssh-pull"
CONFIG_FILE = APP_DIR / "config.json"
DEFAULT_KEY = Path.home() / ".ssh" / "id_ed25519_ucm"
DEFAULT_RENEW_BEFORE = 3600  # renew when less than one hour remains
DEFAULT_CHECK_INTERVAL = 900  # 15 minutes


class UCMError(Exception):
    pass


def utc_now():
    return dt.datetime.now(dt.timezone.utc)


def parse_time(value):
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except (TypeError, ValueError):
        return None


def ensure_ssh_keygen():
    if not shutil.which("ssh-keygen"):
        raise UCMError(
            "ssh-keygen wurde nicht gefunden. Installiere OpenSSH:\n"
            "  Debian/Ubuntu: sudo apt install openssh-client\n"
            "  Termux:        pkg install openssh"
        )


def load_config():
    if not CONFIG_FILE.exists():
        raise UCMError("Noch nicht eingerichtet. Bitte zuerst `setup` ausführen.")
    try:
        config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    except Exception as exc:
        raise UCMError(f"Konfiguration kann nicht gelesen werden: {exc}")
    required = ("base_url", "api_key", "ca_id", "cert_type", "principals", "key_path")
    missing = [key for key in required if not config.get(key)]
    if missing:
        raise UCMError("Unvollständige Konfiguration: " + ", ".join(missing))
    return config


def save_config(config):
    APP_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(config, indent=2), encoding="utf-8")
    try:
        os.chmod(CONFIG_FILE, 0o600)
        os.chmod(APP_DIR, 0o700)
    except OSError:
        pass


def api_request(config, method, endpoint, payload=None):
    url = config["base_url"].rstrip("/") + endpoint
    headers = {
        "Accept": "application/json",
        "X-API-Key": config["api_key"],
        "User-Agent": "ucm-ssh-pull/1.0",
    }
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        try:
            parsed = json.loads(detail)
            detail = parsed.get("message") or parsed.get("error") or detail
        except Exception:
            pass
        raise UCMError(f"UCM API HTTP {exc.code}: {detail[:1200]}")
    except urllib.error.URLError as exc:
        raise UCMError(f"UCM nicht erreichbar: {exc.reason}")
    except TimeoutError:
        raise UCMError("Zeitüberschreitung bei der Verbindung zu UCM.")
    if not raw:
        return {}
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        raise UCMError("UCM hat keine gültige JSON-Antwort zurückgegeben.")


def get_data(response):
    if isinstance(response, dict):
        return response.get("data", response)
    return response


def ensure_key(key_path):
    ensure_ssh_keygen()
    key_path = Path(key_path).expanduser()
    key_path.parent.mkdir(parents=True, exist_ok=True)
    pub_path = Path(str(key_path) + ".pub")
    if not key_path.exists():
        print(f"Erzeuge lokalen Ed25519-Schlüssel: {key_path}")
        subprocess.run(
            ["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key_path)],
            check=True,
        )
        try:
            os.chmod(key_path, 0o600)
            os.chmod(pub_path, 0o644)
        except OSError:
            pass
    if not pub_path.exists():
        with pub_path.open("w", encoding="utf-8") as output:
            subprocess.run(
                ["ssh-keygen", "-y", "-f", str(key_path)],
                check=True, stdout=output,
            )
    return key_path, pub_path


def get_cas(config):
    response = api_request(config, "GET", "/ssh/cas")
    data = get_data(response)
    if isinstance(data, dict):
        data = data.get("items", data.get("cas", []))
    if not isinstance(data, list):
        raise UCMError("UCM lieferte keine erkennbare SSH-CA-Liste.")
    return data


def setup():
    print("=== UCM SSH Pull – Einrichtung ===")
    base_url = input("UCM-Adresse (z. B. https://pki.example.com:8443): ").strip()
    if not base_url:
        raise UCMError("Die UCM-Adresse darf nicht leer sein.")
    base_url = base_url.rstrip("/")
    if not base_url.endswith("/api/v2"):
        base_url += "/api/v2"

    api_key = getpass.getpass("UCM API-Key: ").strip()
    if not api_key:
        raise UCMError("Der API-Key darf nicht leer sein.")

    config = {
        "base_url": base_url,
        "api_key": api_key,
    }

    print("\nLese verfügbare SSH-CAs ...")
    cas = get_cas(config)
    if not cas:
        raise UCMError("UCM hat keine SSH-CAs zurückgegeben.")

    print("\nVerfügbare SSH-CAs:")
    for ca in cas:
        ca_id = ca.get("id", "?")
        name = ca.get("descr") or ca.get("name") or f"SSH-CA {ca_id}"
        ca_type = ca.get("ca_type") or ca.get("type") or "unbekannt"
        print(f"  {ca_id}: {name} (Typ: {ca_type})")

    selected = input("\nID der gewünschten SSH-CA: ").strip()
    ca = next((item for item in cas if str(item.get("id")) == selected), None)
    if ca is None:
        raise UCMError("Diese CA-ID wurde in der Liste nicht gefunden.")

    cert_type = (ca.get("ca_type") or ca.get("type") or "").lower()
    if cert_type not in ("user", "host"):
        cert_type = input("Zertifikatstyp (user/host): ").strip().lower()
    if cert_type not in ("user", "host"):
        raise UCMError("Zertifikatstyp muss user oder host sein.")

    principal_text = input(
        "Principals (kommagetrennt, z. B. jannik oder server.example.com): "
    ).strip()
    principals = [item.strip() for item in principal_text.split(",") if item.strip()]
    if not principals or any("," in item for item in principals):
        raise UCMError("Mindestens ein gültiger Principal ist erforderlich.")

    ttl_text = input("Gültigkeit in Stunden [24]: ").strip()
    ttl_hours = int(ttl_text) if ttl_text else 24
    if ttl_hours < 1 or ttl_hours > 87600:
        raise UCMError("Gültigkeit muss zwischen 1 und 87600 Stunden liegen.")

    key_default = str(DEFAULT_KEY)
    key_text = input(f"Pfad zum lokalen SSH-Key [{key_default}]: ").strip()
    key_path = Path(key_text or key_default).expanduser()

    renew_text = input("Vor Ablauf erneuern, wenn weniger als Stunden verbleiben [1]: ").strip()
    renew_hours = float(renew_text) if renew_text else 1.0
    if renew_hours < 0:
        raise UCMError("Der Erneuerungszeitraum darf nicht negativ sein.")

    config.update({
        "ca_id": ca["id"],
        "ca_name": ca.get("descr") or ca.get("name") or f"SSH-CA {ca['id']}",
        "cert_type": cert_type,
        "principals": principals,
        "validity_seconds": ttl_hours * 3600,
        "renew_before_seconds": int(renew_hours * 3600),
        "key_path": str(key_path),
    })

    ensure_key(key_path)
    save_config(config)
    print(f"\nEinrichtung abgeschlossen. Konfiguration: {CONFIG_FILE}")
    print(f"Privater Schlüssel: {key_path}")
    print(f"Zertifikat:         {key_path}-cert.pub")
    print("\nAls Nächstes: python ucm-ssh-pull.py run")


def read_local_certificate(config):
    cert_path = Path(config["key_path"] + "-cert.pub")
    if not cert_path.exists():
        return None, cert_path
    try:
        result = subprocess.run(
            ["ssh-keygen", "-L", "-f", str(cert_path)],
            check=True, capture_output=True, text=True,
        )
    except subprocess.CalledProcessError as exc:
        raise UCMError(f"Lokales SSH-Zertifikat ist ungültig: {exc.stderr.strip()}")
    return result.stdout, cert_path


def certificate_principals(output):
    """Return the principals actually embedded in an OpenSSH certificate."""
    principals = []
    in_block = False
    for line in output.splitlines():
        stripped = line.strip()
        if stripped == "Principals:":
            in_block = True
            continue
        if in_block:
            if not stripped:
                continue
            if stripped.startswith(("Critical Options:", "Extensions:", "Valid:", "Key ID:")):
                break
            principals.append(stripped)
    return principals


def cert_needs_renewal(config):
    output, cert_path = read_local_certificate(config)
    if output is None:
        return True, "Noch kein Zertifikat vorhanden", None

    configured = sorted(set(config["principals"]))
    issued = sorted(set(certificate_principals(output)))
    if issued != configured:
        return (
            True,
            "Zertifikat-Principals weichen von der Konfiguration ab "
            f"(Zertifikat: {', '.join(issued) or 'keine'}; "
            f"Konfiguration: {', '.join(configured)}).",
            cert_path,
        )

    valid_to = None
    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("Valid:"):
            # OpenSSH prints: Valid: from ... to ...
            marker = " to "
            if marker in stripped:
                valid_to = parse_time(stripped.split(marker, 1)[1])
                break

    if valid_to is None:
        return True, "Ablaufdatum konnte nicht ermittelt werden", cert_path

    remaining = (valid_to - utc_now()).total_seconds()
    renew_before = int(config.get("renew_before_seconds", DEFAULT_RENEW_BEFORE))
    if remaining <= renew_before:
        return True, f"Zertifikat läuft in {max(0, int(remaining // 60))} Minuten ab", cert_path
    return False, f"Zertifikat gültig bis {valid_to.isoformat()}", cert_path


def issue(config):
    ensure_ssh_keygen()
    key_path, pub_path = ensure_key(config["key_path"])
    public_key = pub_path.read_text(encoding="utf-8").strip()
    if not public_key.startswith(("ssh-ed25519 ", "ssh-rsa ", "ecdsa-sha2-")):
        raise UCMError("Die lokale Public-Key-Datei enthält keinen unterstützten SSH-Key.")

    payload = {
        "ca_id": config["ca_id"],
        "cert_type": config["cert_type"],
        "public_key": public_key,
        "principals": config["principals"],
        "validity_seconds": int(config.get("validity_seconds", 86400)),
    }

    print("Fordere SSH-Zertifikat bei UCM an ...")
    response = api_request(config, "POST", "/ssh/certificates", payload)
    data = get_data(response)
    certificate = data.get("certificate") if isinstance(data, dict) else None
    if not certificate or not certificate.startswith(
        ("ssh-ed25519-cert-v01@", "ssh-rsa-cert-v01@", "ecdsa-sha2-")
    ):
        raise UCMError("UCM-Antwort enthält kein erkennbares OpenSSH-Zertifikat.")

    cert_path = Path(str(key_path) + "-cert.pub")
    temp_path = Path(str(cert_path) + ".tmp")
    temp_path.write_text(certificate.strip() + "\n", encoding="utf-8")
    try:
        os.chmod(temp_path, 0o644)
    except OSError:
        pass

    # Validate the certificate and its actual principals before replacing
    # the previous working certificate.
    try:
        validation = subprocess.run(
            ["ssh-keygen", "-L", "-f", str(temp_path)],
            check=True, capture_output=True, text=True,
        )
    except subprocess.CalledProcessError as exc:
        temp_path.unlink(missing_ok=True)
        raise UCMError(f"UCM lieferte ein ungültiges SSH-Zertifikat: {exc.stderr.strip()}")

    expected_principals = sorted(set(config["principals"]))
    issued_principals = sorted(set(certificate_principals(validation.stdout)))
    if issued_principals != expected_principals:
        temp_path.unlink(missing_ok=True)
        raise UCMError(
            "UCM hat nicht alle angeforderten Principals in das Zertifikat "
            "übernommen. Angefordert: "
            f"{', '.join(expected_principals)}; ausgestellt: "
            f"{', '.join(issued_principals) or 'keine'}. "
            "Prüfe in UCM bei MAIN-SSH die Einstellung "
            "'Allowed Principals' und erlaube dort 'admin' und 'user'. "
            "Das bisherige Zertifikat wurde nicht überschrieben."
        )

    temp_path.replace(cert_path)
    cert_id = data.get("id", "unbekannt")
    valid_to = data.get("valid_to", "unbekannt")
    print("SSH-Zertifikat erfolgreich gespeichert.")
    print(f"  Zertifikat-ID: {cert_id}")
    print(f"  Gültig bis:    {valid_to}")
    print(f"  Datei:         {cert_path}")
    print("\nSSH-Verwendung:")
    print(f"  ssh -i {key_path} -o CertificateFile={cert_path} BENUTZER@HOST")


def run_once():
    config = load_config()
    needed, reason, _ = cert_needs_renewal(config)
    print(reason)
    if needed:
        issue(config)
    else:
        print("Keine Erneuerung erforderlich.")


def status():
    config = load_config()
    needed, reason, cert_path = cert_needs_renewal(config)
    print(f"UCM:          {config['base_url']}")
    print(f"SSH-CA:       {config.get('ca_name', config['ca_id'])} (ID {config['ca_id']})")
    print(f"Typ:          {config['cert_type']}")
    print(f"Principals (Config):     {', '.join(config['principals'])}")
    if cert_path and cert_path.exists():
        output, _ = read_local_certificate(config)
        actual = certificate_principals(output or "")
        print(f"Principals (Zertifikat): {', '.join(actual) or 'keine'}")
    print(f"Privater Key: {config['key_path']}")
    print(f"Zertifikat:   {cert_path}")
    print(f"Status:       {reason}")
    if needed:
        print("Aktion:       Erneuerung beim nächsten `run` erforderlich.")
    else:
        print("Aktion:       Keine.")


def watch(interval):
    if interval < 30:
        raise UCMError("Das Prüfintervall muss mindestens 30 Sekunden betragen.")
    print(f"UCM SSH Pull läuft. Prüfung alle {interval} Sekunden. Abbruch mit Ctrl+C.")
    while True:
        try:
            run_once()
        except UCMError as exc:
            print(f"FEHLER: {exc}", file=sys.stderr)
        except Exception as exc:
            print(f"Unerwarteter Fehler: {exc}", file=sys.stderr)
        time.sleep(interval)


def main():
    parser = argparse.ArgumentParser(
        description="Einfacher UCM SSH-Zertifikats-Client für Linux und Termux"
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("setup", help="UCM-Verbindung und SSH-CA einrichten")
    sub.add_parser("run", help="Zertifikat ausstellen oder rechtzeitig erneuern")
    sub.add_parser("status", help="Lokalen Zertifikatsstatus anzeigen")
    watch_parser = sub.add_parser("watch", help="Automatisch regelmäßig prüfen und erneuern")
    watch_parser.add_argument(
        "--interval", type=int, default=DEFAULT_CHECK_INTERVAL,
        help="Prüfintervall in Sekunden (Standard: 900 = 15 Minuten)",
    )
    args = parser.parse_args()

    try:
        if args.command == "setup":
            setup()
        elif args.command == "run":
            run_once()
        elif args.command == "status":
            status()
        elif args.command == "watch":
            watch(args.interval)
    except KeyboardInterrupt:
        print("\nBeendet.")
    except (UCMError, ValueError, OSError, subprocess.CalledProcessError) as exc:
        print(f"FEHLER: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()