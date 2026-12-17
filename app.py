"""Story Reel Studio server: serves the app and makes the narration voice with Sarvam AI."""
import base64, hmac, io, os, re, threading, time, wave
from collections import deque
from flask import Flask, jsonify, request, send_from_directory

HERE = os.path.dirname(os.path.abspath(__file__))
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2_000_000

KEY = os.environ.get("SARVAM_API_KEY", "").strip()
PIN = os.environ.get("APP_PIN", "").strip()
MODEL = os.environ.get("SARVAM_MODEL", "bulbul:v4-flash")
LANG = os.environ.get("SARVAM_LANG", "hi-IN")
TRANSLIT = os.environ.get("SARVAM_TRANSLIT", "1") != "0"
MAX_PER_HOUR = int(os.environ.get("MAX_PER_HOUR", "30"))

DEFAULT_SPEAKER = {
    "man": "shubh_hi_stories_dramatic",
    "woman": "ritu_hi_reels",
    "boy": "kunal_hi_kids",
    "girl": "chhavi_hi_kids",
}
SPEAKER_RE = re.compile(r"^[a-z]+_[a-z]+_[a-z_]+$")
LEAD, MIN_SLOT = 0.3, 1.5  # seconds of quiet before each line, shortest scene

_hits, _lock = deque(), threading.Lock()


def pin_ok():
    return (not PIN) or hmac.compare_digest(request.headers.get("X-Pin", ""), PIN)


def rate_ok():
    now = time.time()
    with _lock:
        while _hits and now - _hits[0] > 3600:
            _hits.popleft()
        if len(_hits) >= MAX_PER_HOUR:
            return False
        _hits.append(now)
        return True


def client():
    from sarvamai import SarvamAI
    return SarvamAI(api_subscription_key=KEY)


def translit(cl, text):
    """Hinglish (Roman letters) -> Devanagari so the Hindi voice reads it clearly."""
    try:
        r = cl.text.transliterate(input=text, source_language_code="en-IN",
                                  target_language_code="hi-IN")
        out = (getattr(r, "transliterated_text", "") or "").strip()
        return out or text
    except Exception:
        return text


def tts_wav(cl, text, speaker, pace):
    last = None
    for attempt in range(3):
        try:
            r = cl.text_to_speech.convert(text=text, language_code=LANG, model=MODEL,
                                          speaker=speaker, pace=pace)
            return base64.b64decode("".join(r.audios))
        except Exception as e:  # retry on rate limits / hiccups
            last = e
            time.sleep(1.5 * (attempt + 1))
    raise last


def read_wav(raw):
    if raw[:4] != b"RIFF":
        raise ValueError("Voice service did not return a WAV file")
    with wave.open(io.BytesIO(raw)) as w:
        return (w.getnchannels(), w.getsampwidth(), w.getframerate()), w.readframes(w.getnframes())


def silence(p, sec):
    return b"\x00" * (max(0, int(round(sec * p[2]))) * p[0] * p[1])


def num(v, lo, hi, default):
    try:
        return min(hi, max(lo, float(v)))
    except (TypeError, ValueError):
        return default


@app.get("/")
def home():
    return send_from_directory(HERE, "index.html")


@app.get("/health")
def health():
    return jsonify(ok=True, sarvam_key=bool(KEY), pin_required=bool(PIN))


@app.get("/diag")
def diag():
    """Open /diag?pin=YOURCODE in the browser to see exactly what the voice service says."""
    if PIN and not hmac.compare_digest(request.args.get("pin", request.headers.get("X-Pin", "")), PIN):
        return jsonify(error="Add ?pin=YOURCODE to the address."), 401
    if not rate_ok():
        return jsonify(error="Hourly limit reached."), 429
    res = {"key_set": bool(KEY), "model": MODEL, "language": LANG}
    if not KEY:
        res["error"] = "SARVAM_API_KEY is not set on Render (Environment tab)."
        return jsonify(res)
    try:
        cl = client()
        try:
            r = cl.text.transliterate(input="namaste doston", source_language_code="en-IN",
                                      target_language_code="hi-IN")
            res["transliterate"] = "ok: " + str(getattr(r, "transliterated_text", ""))
        except Exception as e:
            res["transliterate"] = "failed (voice still works): %s" % e
        raw = base64.b64decode("".join(cl.text_to_speech.convert(
            text="नमस्ते दोस्तों", language_code=LANG, model=MODEL,
            speaker=DEFAULT_SPEAKER["man"], pace=0.9).audios))
        res["voice"] = "ok: %d bytes, %s" % (len(raw), "WAV" if raw[:4] == b"RIFF" else "not WAV")
    except Exception as e:
        res["voice"] = "FAILED: %s" % e
    return jsonify(res)


@app.post("/api/narrate")
def narrate():
    if not pin_ok():
        return jsonify(error="Wrong or missing access code."), 401
    if not KEY:
        return jsonify(error="SARVAM_API_KEY is not set on the server."), 500
    data = request.get_json(silent=True) or {}
    scenes = data.get("scenes") or []
    if not scenes or len(scenes) > 40:
        return jsonify(error="Send between 1 and 40 scenes."), 400
    if sum(len(str(s.get("text", ""))) for s in scenes) > 6000:
        return jsonify(error="Narration is too long."), 400
    who = data.get("who", "woman")
    speaker = data.get("speaker") or DEFAULT_SPEAKER.get(who, DEFAULT_SPEAKER["woman"])
    if not SPEAKER_RE.match(str(speaker)):
        return jsonify(error="Unknown voice name."), 400
    pace = num(data.get("pace"), 0.6, 1.5, 0.9)
    use_translit = bool(data.get("translit", True)) and TRANSLIT
    if not rate_ok():
        return jsonify(error="Hourly limit reached. Try again later."), 429
    try:
        cl = client()
        parts, params = [], None
        for s in scenes:
            text = str(s.get("text", "")).strip()[:900]
            pause = num(s.get("pause"), 0, 5, 0.5)
            d = num(s.get("d"), 1, 40, 3)
            if not text:
                parts.append(("quiet", d))
                continue
            spoken = translit(cl, text) if use_translit else text
            p, frames = read_wav(tts_wav(cl, spoken, speaker, pace))
            if params is None:
                params = p
            elif p != params:
                raise ValueError("Voice service returned mixed audio formats")
            parts.append(("clip", frames, p[0] * p[1] * p[2], pause))
        params = params or (1, 2, 22050)
        out, slots = bytearray(), []
        for item in parts:
            if item[0] == "quiet":
                out += silence(params, item[1])
                slots.append(round(item[1], 2))
            else:
                _, frames, bps, pause = item
                dur = len(frames) / bps
                slot = max(MIN_SLOT, LEAD + dur + pause)
                out += silence(params, LEAD) + frames + silence(params, slot - LEAD - dur)
                slots.append(round(slot, 2))
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(params[0]); w.setsampwidth(params[1]); w.setframerate(params[2])
            w.writeframes(bytes(out))
        return jsonify(audio=base64.b64encode(buf.getvalue()).decode(), mime="audio/wav",
                       d=slots, speaker=speaker, seconds=round(sum(slots), 1))
    except Exception as e:
        return jsonify(error="Voice failed: %s" % e), 502


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
