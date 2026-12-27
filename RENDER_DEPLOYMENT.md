# Render deployment

Run the web service with one process:

```text
python app.py
```

The app binds to `0.0.0.0` and reads the hosting `PORT` environment variable, with `8000` as the local fallback.

Configure `SARVAM_API_KEY` in the Render service's environment settings. Do not commit the value or an `.env` file.

Render's default ephemeral disk is reset on redeploy and restart. `data/ledger.json`, generated audio, and `/share/<id>` links can therefore be lost or stop resolving across resets unless a persistent disk is attached and the application storage paths are configured to use it.
