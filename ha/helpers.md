# Home Assistant Helpers

Create these in **Settings → Devices & Services → Helpers**. Omit any initial value so the last state survives a restart.

## Heise DL letzter Erfolg

- Type: Date and/or time (`input_datetime`)
- Name: `Heise DL letzter Erfolg`
- Date: on
- Time: on
- Expected entity: `input_datetime.heise_dl_letzter_erfolg`

## Heise DL letzter Status

- Type: Text (`input_text`)
- Name: `Heise DL letzter Status`
- Maximum length: 255
- Expected entity: `input_text.heise_dl_letzter_status`

The webhook automation writes both helpers after every reported run. The watchdog uses the datetime helper.
