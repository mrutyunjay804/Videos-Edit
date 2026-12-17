# Story Reel Studio (one-tap voice + video)

Files: app.py, index.html, requirements.txt, render.yaml (keep them all in the main folder of the repo).

## Deploy (free Render plan)
1. Make a new GitHub repo and upload these 4 files + this README.
2. Get a Sarvam API key: dashboard.sarvam.ai -> Key Management.
3. On Render: New -> Blueprint -> pick the repo (it reads render.yaml). 
   Or New -> Web Service: Build `pip install -r requirements.txt`, Start `gunicorn app:app --workers 1 --threads 4 --timeout 120`.
4. Add environment variables: SARVAM_API_KEY (your key) and APP_PIN (any code you choose, stops strangers using your credits).
5. Open the Render link, add it to your home screen.

## Make a video
1. Story -> Scenes (paste the story).
2. Open the Narration panel, choose narrator + style, tap Test voice.
3. Tap One tap: voice + video. Keep the screen on. The MP4 saves itself at the end.

## Optional environment variables
SARVAM_MODEL (default bulbul:v4-flash), SARVAM_LANG (default hi-IN), SARVAM_TRANSLIT=0 to send Hinglish as typed, MAX_PER_HOUR (default 30).

Note: the free Render plan sleeps when idle. The first open after a break can take about a minute.
