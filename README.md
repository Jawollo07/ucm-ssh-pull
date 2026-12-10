# UCM SSH Pull

Ein kleiner Client, der SSH-Zertifikate über die REST-API von **Ultimate Certificate Manager (UCM)** anfordert und lokal erneuert. Funktioniert unter Linux und Android-Termux.

- Der private SSH-Schlüssel wird lokal erzeugt und verlässt das Gerät nicht.
- An UCM wird nur der öffentliche Schlüssel zum Signieren gesendet.
- Das Zertifikat wird als `<key>-cert.pub` neben dem privaten Schlüssel abgelegt.
- Es werden nur Python-Standardbibliothek und OpenSSH (`ssh-keygen`) benötigt.

> **Hinweis:** Die API-Routen und Request-Felder orientieren sich an der UCM-v2-API-Referenz. Ein echter Ausstellungstest muss mit der eigenen UCM-Instanz und den dort konfigurierten CA-Regeln erfolgen.

## Installation

### Ubuntu / Debian

```bash
sudo apt update
sudo apt install python3 openssh-client git gh
gh auth login
gh repo clone Jawollo07/ucm-ssh-pull
cd ucm-ssh-pull
chmod +x ucm-ssh-pull.py
```

### Android-Termux

```bash
pkg update
pkg install python openssh git gh
gh auth login
gh repo clone Jawollo07/ucm-ssh-pull
cd ucm-ssh-pull
chmod +x ucm-ssh-pull.py
```

## UCM einrichten

Erstelle in UCM einen API-Key mit mindestens diesen Berechtigungen:

- `read:ssh_cas` – verfügbare SSH-CAs auflisten
- `write:ssh` – SSH-Zertifikat signieren

Danach:

```bash
python3 ucm-ssh-pull.py setup
```

Der Setup-Dialog fragt nach UCM-URL, API-Key, SSH-CA, Zertifikatstyp, Principals und Gültigkeitsdauer. Die URL kann als Basisadresse eingegeben werden; `/api/v2` wird automatisch ergänzt.

## Befehle

| Befehl | Funktion |
|---|---|
| `python3 ucm-ssh-pull.py setup` | Erstkonfiguration und lokalen Ed25519-Key anlegen |
| `python3 ucm-ssh-pull.py run` | Zertifikat anfordern oder bei Bedarf erneuern |
| `python3 ucm-ssh-pull.py status` | Konfiguration und tatsächlich ausgestellte Principals vergleichen |
| `python3 ucm-ssh-pull.py watch` | Alle 15 Minuten prüfen und bei Bedarf erneuern |
| `python3 ucm-ssh-pull.py watch --interval 300` | Prüfintervall auf 5 Minuten setzen |

`watch` läuft im Vordergrund und wird mit `Ctrl+C` beendet. Es wird absichtlich kein systemd-Dienst oder Termux-Boot-Setup automatisch installiert.

`run` vergleicht vor der Erneuerung auch die im Zertifikat signierten Principals mit der Konfiguration. Wurde die Principal-Liste geändert, fordert der Client automatisch ein neues Zertifikat an. `status` zeigt beide Listen getrennt. Ein von UCM mit falschen oder unvollständigen Principals ausgestelltes Zertifikat wird nicht über das bisherige Zertifikat geschrieben.

## Bash-Kommandos: ssh-root und ssh-jannik

Die Datei `bash/ucm-ssh-aliases.sh` stellt Funktionen bereit, die das jeweils aktuelle Zertifikat verwenden.

In `~/.bashrc` ergänzen (Pfad bei Bedarf anpassen):

```bash
source "$HOME/ucm-ssh-pull/bash/ucm-ssh-aliases.sh"
```

Neu laden:

```bash
source ~/.bashrc
```

Verwendung:

```bash
ssh-root 192.168.10.2
ssh-root server.mcjj.de
ssh-jannik server.mcjj.de
ssh-jannik server.mcjj.de uptime
```

Die Funktionen verwenden standardmäßig:

- Private Key: `~/.ssh/id_ed25519_ucm`
- Zertifikat: `~/.ssh/id_ed25519_ucm-cert.pub`

Alternative Pfade können über `UCM_SSH_KEY` und `UCM_SSH_CERT` gesetzt werden.

## Dateien und Sicherheit

| Datei | Inhalt |
|---|---|
| `~/.ucm-ssh-pull/config.json` | UCM-URL, API-Key und Zertifikatseinstellungen (Dateirechte 0600) |
| `~/.ssh/id_ed25519_ucm` | Privater Schlüssel |
| `~/.ssh/id_ed25519_ucm.pub` | Öffentlicher Schlüssel |
| `~/.ssh/id_ed25519_ucm-cert.pub` | Aktuelles SSH-Zertifikat |

**Niemals** `config.json`, private Schlüssel oder persönliche Zertifikate committen. Die `.gitignore`-Datei schließt diese Dateien aus. TLS-Zertifikatsprüfung ist standardmäßig aktiv und wird nicht deaktiviert.

## API

Verwendete UCM-v2-Routen:

- `GET /api/v2/ssh/cas`
- `POST /api/v2/ssh/certificates`

Referenz: [UCM API Reference](https://github-wiki-see.page/m/NeySlim/ultimate-ca-manager/wiki/API-Reference)

## MobaXterm (Windows)

UCM SSH certificates müssen mit einem OpenSSH-Client verwendet werden, der die Option `CertificateFile` unterstützt. MobaXterms grafischer SSH-Session-Client basiert auf PuTTY; deshalb wird für diese Zertifikate ausdrücklich **Start local terminal** mit OpenSSH empfohlen. Eine GUI-Session, in der nur unter **Advanced SSH settings → Use private key** der private Schlüssel ausgewählt wird, reicht für OpenSSH-Zertifikate nicht aus.

### 1. MobaXterm vorbereiten

1. Öffne **Settings → Configuration → General**.
2. Stelle **Persistent home directory** und **Persistent root directory** auf dauerhafte Verzeichnisse ein. MobaXterm weist darauf hin, dass das Standard-Terminalverzeichnis temporär sein kann.
3. Öffne **Start local terminal**.
4. Prüfe, ob Python und OpenSSH verfügbar sind:

   ```bash
   python3 --version
   ssh -V
   ssh-keygen -h
   ```

   Benötigt werden Python 3 und `ssh`/`ssh-keygen` aus OpenSSH. Falls sie fehlen, installiere Python 3 und den Windows OpenSSH Client und stelle sicher, dass deren Verzeichnisse im PATH des lokalen Terminals liegen. Alternativ kannst du die UCM-Einrichtung auf Linux/WSL ausführen und Schlüssel/Zertifikat sicher in das persistente MobaXterm-Home kopieren.

### 2. UCM-Client in MobaXterm einrichten

Im **local terminal**:

```bash
gh repo clone Jawollo07/ucm-ssh-pull
cd ucm-ssh-pull
python3 ucm-ssh-pull.py setup
python3 ucm-ssh-pull.py run
```

Wenn `gh` nicht verfügbar ist, lade das Repository als ZIP herunter und entpacke es in dein persistentes Home-Verzeichnis. Die UCM-Konfiguration und der private Schlüssel werden lokal unter `~/.ucm-ssh-pull/` bzw. `~/.ssh/` abgelegt.

### 3. Bash-Funktionen aktivieren

Im MobaXterm-local-terminal:

```bash
printf '\nsource "$HOME/ucm-ssh-pull/bash/ucm-ssh-aliases.sh"\n' >> ~/.bashrc
source ~/.bashrc
```

Verwendung:

```bash
ssh-root 192.168.10.2
ssh-jannik server.mcjj.de
ssh-root server.mcjj.de uptime
```

Die Funktionen verwenden immer das aktuelle `id_ed25519_ucm-cert.pub`, das vom Pull-Script erneuert wird. Die Verbindung wird durch OpenSSH im lokalen Terminal aufgebaut; die grafische PuTTY-basierte Session-Funktion wird dafür nicht verwendet.

### 4. Prüfen, welcher SSH-Client verwendet wird

```bash
command -v ssh
ssh -V
ssh -G -i ~/.ssh/id_ed25519_ucm -o CertificateFile=~/.ssh/id_ed25519_ucm-cert.pub root@localhost | grep -i certificatefile
```

Der letzte Befehl zeigt, ob der lokale OpenSSH-Client die Zertifikatsdatei in seiner effektiven Konfiguration übernimmt. Er baut keine Verbindung auf.

### Hinweis zur GUI

MobaXterms grafische SSH-Session-Einstellungen dokumentieren die Auswahl eines privaten Schlüssels, aber keine separate OpenSSH-Option `CertificateFile`. Verwende für UCM-Zertifikate daher `ssh-root` oder `ssh-jannik` im lokalen Terminal. Für normale Schlüssel-Authentifizierung ohne OpenSSH-Zertifikat kannst du weiterhin GUI-Sessions verwenden.
