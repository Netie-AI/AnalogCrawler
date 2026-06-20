# Prompt — send this to Cursor / Composer to evolve the surveillance dashboard

Upgrade the Crawler Surveillance dashboard at `Analog Crawler/surveillance/` (localhost:2026).

## Current setup
- **Left panel**: Digital Crawler — reads `E:/Digital_KG/state/daemon_state.json`, `manifests/storage_manifest.json`, `logs/daemon.log`
- **Right panel**: Analog Crawler — reads `E:/Analog KG/state/daemon.pid`, `exports/daemon_manifest.json`, `training/training_manifest.json`, `logs/daemon.log`
- **Auto-refresh**: every 5 seconds via `GET /api/status`
- **Manual push**: `POST /api/upload/digital` or `/api/upload/analog` with JSON body

## Upload JSON format
```json
{
  "message": "Human-readable status line shown in log panel",
  "stats": {
    "custom_metric": 123,
    "last_part": "TPS7A47"
  },
  "tasks": [
    {"name": "vision_scan", "progress": 0.85}
  ]
}
```

Combined upload:
```json
POST /api/upload/both
{
  "digital": { "message": "...", "stats": {} },
  "analog": { "message": "...", "stats": {} }
}
```

## Request
1. Add [feature: charts / sparklines / progress bars / image thumbnails / task timeline]
2. Wire [new data source path] into the status collector
3. Keep split layout: Digital left, Analog right
4. Preserve auto-refresh and upload API
5. Use dark surveillance theme, port 2026

## Daemon start scripts
- Digital: `C:\Users\oojia\Digital Crawler\scripts\start_daemon.ps1`
- Analog:  `C:\Users\oojia\Analog Crawler\scripts\start_daemon.ps1`
- Surveillance: `C:\Users\oojia\Analog Crawler\scripts\start_surveillance.ps1`

## Files to edit
- `surveillance/server.py` — API routes
- `surveillance/digital_status.py` — left panel data
- `surveillance/analog_status.py` — right panel data
- `surveillance/static/index.html` — layout
- `surveillance/static/app.js` — refresh + render
- `surveillance/static/style.css` — theme
