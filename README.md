# Heise_dl

Lädt die Heft-PDFs der in `config.yaml` eingetragenen Heise-Select-Produkte aus dem Archiv, legt sie nach Zeitschrift und Jahr ab und meldet den Lauf über austauschbare Notify-Module.

Das Projekt ist ein eigener Downloader für den persönlichen Abo-Zugang. Es lädt dieselben PDFs, die im Browser unter [heise.de/select](https://www.heise.de/select) bereitstehen. Ohne gültiges Abo mit PDF-Download funktioniert der Abruf nicht.

Die Download-Idee orientiert sich an bekannten Community-Skripten wie [Heis-O-Mat](https://github.com/sir106/Heis-O-Mat) und [dl_for_heise](https://github.com/AlexanderMelde/dl_for_heise). Der Code hier ist eigenständig.

## Voraussetzungen

- Digital- oder Plus-Abo bzw. gekaufte Einzelhefte mit PDF-Download für die gewünschten Titel
- Python 3.12 oder Docker
- Später: Synology mit Container Manager und Home Assistant im lokalen Netz

## Einrichtung

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp secrets/heise.env.example secrets/heise.env
```

`secrets/heise.env` ausfüllen. Die Datei ist gitignored und gehört nicht ins Repository.

```env
HEISE_USERNAME=ihre@email.de
HEISE_PASSWORD=...
HA_WEBHOOK_URL=
```

`HA_WEBHOOK_URL` kann leer bleiben, solange Home Assistant remote nicht erreichbar ist.

## Aufruf

Archiv listen, ohne Login und ohne Download:

```bash
PYTHONPATH=src python3 -m heise_dl --dry-run --year 2026
```

Aktuelles Jahr laden und ablegen:

```bash
PYTHONPATH=src python3 -m heise_dl --year 2026
```

Nur von Heise in den lokalen Cache laden:

```bash
PYTHONPATH=src python3 -m heise_dl --download-only --year 2026
```

Nur bereits geladene PDFs in das Ablage-Modul übertragen:

```bash
PYTHONPATH=src python3 -m heise_dl --store-only
```

Gesamtes Archiv laden. Der Katalog `state/catalog.json` merkt sich geladene und abgelegte Hefte, der Lauf ist wiederaufnehmbar:

```bash
PYTHONPATH=src python3 -m heise_dl
```

Ablage, unabhängig vom gewählten Modul:

```text
c't/2026/c't 2026-26.pdf
Mac & i/2026/Mac & i 2026-06.pdf
c't/2022/c't Jahresrückblick 2022.pdf
```

## Katalog und zwei Schritte

Download und Ablage sind getrennt:

1. `--download-only` holt fehlende PDFs von Heise in `downloads/` und schreibt `state/catalog.json`.
2. `--store-only` überträgt Einträge ohne passenden Ablage-Status in das gewählte Store-Modul.

Ein normaler Lauf macht beides nacheinander. Liegt die lokale PDF schon im Katalog und auf der Platte, wird Heise dafür nicht erneut gefragt.

## Module

Ablage und Benachrichtigung sind austauschbar. Die Wahl steht in `config.yaml`.

Ablage-Module:

- `local` für ein lokales Verzeichnis oder ein gemountetes NAS-Laufwerk
- `sftp`
- `ftp`
- `smb`

Notify-Module, auch mehrere gleichzeitig:

- `homeassistant` über `HA_WEBHOOK_URL`
- `webhook` über `NOTIFY_WEBHOOK_URL`
- `smtp` für E-Mail
- `log` schreibt nur ins Lauf-Log

Passwörter für SFTP, FTP, SMB und SMTP gehören in `secrets/heise.env`.

## Tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Docker

```bash
docker compose run --rm heise-dl
```

Zielpfade setzt man über `DOWNLOAD_ROOT`, `LOG_DIR` und `STATE_DIR`.

## Synology später

Sobald das Heimnetz wieder erreichbar ist:

1. Projekt nach `/volume1/docker/heise-dl` legen
2. Share für die PDFs mounten, zum Beispiel `/volume1/Zeitschriften/Heise`
3. `secrets/heise.env` auf dem NAS anlegen
4. In Container Manager das Image bauen
5. Im Aufgabenplaner täglich `scripts/dsm-task.sh` starten, zum Beispiel 06:30

## Home Assistant später

Vorlagen liegen unter `ha/`:

- Helpers: `ha/helpers.md`
- Webhook-Automation: `ha/webhook-automation.yaml`
- Watchdog: `ha/watchdog-automation.yaml`

Webhook-ID: `heise-dl-status`  
Push-Ziel: `notify.mobile_app_oliphonepro`

Die Automation in Home Assistant anlegen, dann in `secrets/heise.env` eintragen:

```env
HA_WEBHOOK_URL=http://homeassistant.local:8123/api/webhook/heise-dl-status
```

Jeder Lauf meldet Erfolg oder Fehler. Der Watchdog meldet, wenn drei Tage kein erfolgreicher Lauf ankam.

## Hinweise

Die PDFs sind personalisiert und nur für den eigenen Gebrauch. Ändert Heise Login oder Download-URLs, schlägt der Lauf fehl und schreibt den Fehler ins Log.
