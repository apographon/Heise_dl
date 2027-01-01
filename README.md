# Heise_dl

Lädt Heft-PDFs der in `config.yaml` eingetragenen Heise-Select-Produkte, legt sie nach Zeitschrift und Jahr ab und meldet den Lauf über austauschbare Notify-Module.

Das Projekt ist ein eigener Downloader für den persönlichen Zugang. Es lädt dieselben PDFs, die im Browser unter [heise.de/select](https://www.heise.de/select) bereitstehen. Welche Hefte wirklich gehen, hängt vom Abo und von Einzelkäufen ab. Die HTML-Übersicht zeigt das Heft für Heft.

Die Download-Idee orientiert sich an bekannten Community-Skripten wie [Heis-O-Mat](https://github.com/sir106/Heis-O-Mat) und [dl_for_heise](https://github.com/AlexanderMelde/dl_for_heise). Der Code hier ist eigenständig.

## Voraussetzungen

- Digital- oder Plus-Abo bzw. gekaufte Einzelhefte mit PDF-Download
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

## Produkte

`config.yaml` listet alle Select-Produkte mit Heftarchiv:

| Slug | Titel |
| --- | --- |
| `ct` | c't |
| `tr` | MIT Technology Review |
| `ix` | iX |
| `ct-foto` | c't Fotografie |
| `mac-and-i` | Mac & i |
| `make` | Make |
| `ct-wissen` | c't Special, Alias `ct-special` |
| `ix-special` | iX special |
| `heise-online-sonderhefte` | heise online Special |
| `wissen` | Wissen |

Ein Lauf ohne `--magazine` prüft alle Titel. Ob ein Heft downloadbar ist, entscheidet der Zugang des Kontos, nicht die Liste in der Konfiguration. Sonderhefte und ältere Jahrgänge sind oft nicht Teil des Abos.

## HTML-Übersicht

Vor größeren Downloads zuerst die Übersicht erzeugen:

```bash
PYTHONPATH=src python3 -m heise_dl --overview
```

Die Datei liegt danach unter `state/overview.html`. Sie zeigt einen Baum Zeitschrift → Jahr → Heft. Jedes Heft hat die Status downloadbar, heruntergeladen und hochgeladen. Gekaufte Einzelhefte sind zusätzlich markiert.

`--overview` braucht den Login. Bereits geprüfte Zugriffe stehen in `state/access.json`, ein zweiter Lauf fragt Heise nur für neue Hefte. `--year` und `--magazine` gelten auch hier.

```bash
PYTHONPATH=src python3 -m heise_dl --overview --magazine ct --year 2026
```

## Aufruf

Archiv listen, ohne PDF-Download. Wenn Zugangsdaten vorhanden sind, listet der Probelauf auch Digitalkäufe:

```bash
PYTHONPATH=src python3 -m heise_dl --dry-run --year 2026
```

Aktuelles Jahr laden und ablegen:

```bash
PYTHONPATH=src python3 -m heise_dl --year 2026
```

Nur bestimmte Titel:

```bash
PYTHONPATH=src python3 -m heise_dl --magazine ct --magazine mac-and-i --year 2026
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

Heise drosselt schnelle PDF-Abrufe. Zwischen Downloads wartet der Lauf `pause_between_downloads_sec`, bei Serverpausen zusätzlich. Ein vollständiger Archivlauf gehört deshalb auf eine stabile Leitung und kann lange dauern.

## Digitalkäufe

Zusätzlich zu den Archivheften liest der Lauf Digitalkäufe aus Select unter [Meine Hefte](https://www.heise.de/select/meine-gekauften-hefte) und aus der Bestellhistorie unter [shop.heise.de/account/order](https://shop.heise.de/account/order). Print-Bestellungen und Abos ohne Einzelheft-Download werden übersprungen. Ein Kauf, der schon im Archivlauf vorkommt, wird nicht doppelt geladen.

## Katalog und zwei Schritte

Download und Ablage sind getrennt:

1. `--download-only` holt fehlende PDFs von Heise in `downloads/` und schreibt `state/catalog.json`.
2. `--store-only` überträgt Einträge ohne passenden Ablage-Status in das gewählte Store-Modul.

Ein normaler Lauf macht beides nacheinander. Liegt die lokale PDF schon im Katalog und auf der Platte, wird Heise dafür nicht erneut gefragt.

Ablage, unabhängig vom gewählten Modul:

```text
c't/2026/c't 2026-26.pdf
Mac & i/2026/Mac & i 2026-06.pdf
c't/2022/c't Jahresrückblick 2022.pdf
```

Laufzeitdaten unter `downloads/`, `logs/` und `state/` sind gitignored.

Jeder Lauf schreibt eine eigene Datei `logs/heise_dl-YYYYMMDD-HHMMSS-ffffff.log`. Es bleiben die letzten 10 Lauf-Logs erhalten, ältere werden beim Start des nächsten Laufs gelöscht.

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
Push-Ziel: `notify.oliphonepro`

Die Automation in Home Assistant anlegen, dann in `secrets/heise.env` eintragen:

```env
HA_WEBHOOK_URL=http://192.168.178.8:8123/api/webhook/heise-dl-status
```

Jeder Lauf meldet Erfolg oder Fehler. Der Watchdog meldet, wenn drei Tage kein erfolgreicher Lauf ankam.

## Hinweise

Die PDFs sind personalisiert und nur für den eigenen Gebrauch. Ändert Heise Login oder Download-URLs, schlägt der Lauf fehl und schreibt den Fehler ins Log.
