"""Wake-name detection + command parsing for Draiks. Pure functions, unit-testable."""
import difflib
import re

WAKE_VARIANTS = {
    "draiks", "draik", "drakes", "drake", "drex", "drax", "drayks",
    "drikes", "dranks", "breaks", "draggs", "drak", "jaiks", "draigs",
}

APP_ALIASES = {
    "spotify": "spotify",
    "brave": "brave",
    "browser": "brave",
    "vs code": "vscode",
    "vscode": "vscode",
    "visual studio code": "vscode",
    "code": "vscode",
    "arthur": "arthur",
}


# Whisper mishearings -> real app names (from Mohammed's live log 2026-12-17)
APP_NAME_FIXES = {
    "chagipity": "chatgpt", "chat gpt": "chatgpt", "chat jpd": "chatgpt",
    "chat gpd": "chatgpt", "chat gp": "chatgpt", "chat": "chatgpt",
    "cloud": "claude", "clawed": "claude", "claud": "claude", "close": "claude",
    "whats app": "whatsapp", "whatsapp": "whatsapp",
    "spotfy": "spotify", "spotify": "spotify",
    "tele gram": "telegram", "discord": "discord",
    "vs code": "vscode", "visual studio code": "vscode",
}


KNOWN_APPS = ["spotify", "brave", "whatsapp", "telegram", "discord", "claude",
              "chatgpt", "youtube", "gmail", "github", "instagram", "vscode",
              "cursor", "steam", "word", "excel", "powerpoint", "onenote",
              "outlook", "teams", "linkedin", "blender", "vlc", "arthur",
              "settings", "calculator", "notepad", "terminal", "grok"]


def fix_app_name(target: str) -> str:
    target = target.strip()
    if target in APP_NAME_FIXES:
        return APP_NAME_FIXES[target]
    for wrong, right in APP_NAME_FIXES.items():
        if wrong in target and len(wrong) > 4:
            return right
    # Fuzzy relate: "spotfy", "whatsap", "discard" -> closest known app
    close = difflib.get_close_matches(target, KNOWN_APPS, n=1, cutoff=0.72)
    return close[0] if close else target


# Mohammed's common words as Whisper mishears them -> intended word
WORD_FIXES = {
    "massage": "message", "mesage": "message", "opan": "open",
    "clothes": "close", "cloze": "close", "volum": "volume",
    "author": "arthur", "darshid": "tharsith", "tharshith": "tharsith",
    "fee": "feee", "resonence": "resonance", "watsapp": "whatsapp",
    "whatsap": "whatsapp", "discard": "discord", "spotfy": "spotify",
    "utube": "youtube", "you tube": "youtube", "g mail": "gmail",
    "git hub": "github", "access for sure": "access for sure",
    "discod": "discord", "telegrm": "telegram", "bravee": "brave",
    "youtub": "youtube", "gamil": "gmail", "githb": "github",
    "impedence": "impedance", "capaciter": "capacitor",
    "inducter": "inductor", "transister": "transistor",
    "op amp": "opamp", "flip flop": "flip-flop", "tiristor": "thyristor",
    "smash buddy": "smash buddy", "delete for sure": "delete for sure",
    "emr": "emf", "e m f": "emf", "jaiks": "draiks", "drakes": "draiks",
    "bro code": "bro code", "say less": "say less",
    "off line": "offline", "on line": "online", "off-line": "offline",
    "refine his tears": "refine his ears", "refine tears": "refine ears",
    "rithoo": "rithu", "rehaan": "rehan", "mohamed": "mohammed",
    "cue": "queue", "play list": "playlist", "spotfy": "spotify",
    "shuffel": "shuffle", "lyriks": "lyrics", "pod cast": "podcast",
}


def fix_words(c: str) -> str:
    for wrong, right in WORD_FIXES.items():
        c = re.sub(rf"\b{re.escape(wrong)}\b", right, c)
    return c


CONTACT_FIXES = {"darshid": "Tharsith", "tharsith": "Tharsith",
                 "tharshith": "Tharsith", "gay": "Tharsith",
                 "rithu": "Rithuu", "ritu": "Rithuu", "rithoo": "Rithuu"}


def fix_contact(name: str) -> str:
    return CONTACT_FIXES.get(name.strip().lower(), name.strip().title())


def normalise(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _is_wake_token(tok: str) -> bool:
    if tok in WAKE_VARIANTS:
        return True
    return difflib.SequenceMatcher(None, tok, "draiks").ratio() >= 0.72


def extract_command(text: str):
    """Return command text after the wake name, '' if wake only, None if no wake."""
    toks = normalise(text).split()
    for i, tok in enumerate(toks[:2]):  # wake name at start ("hey Draiks" ok); mid-sentence mentions ignored
        if _is_wake_token(tok):
            return " ".join(toks[i + 1:])
    return None



STOPWORDS = {"the", "a", "an", "for", "of", "on", "in", "to", "please", "up",
             "is", "are", "it", "that", "this", "me", "my", "you", "i"}


def meaningful_words(text: str):
    return [w for w in text.split() if w not in STOPWORDS]


def clean_search_query(q: str) -> str:
    """Strip filler Whisper adds around searches: 'search of google emf' -> 'emf'."""
    q = q.strip()
    q = re.sub(r"^(for|of|on|in)\s+(google\s+)?", "", q)
    q = re.sub(r"\s+(on|in)\s+google$", "", q)
    q = re.sub(r"^google\s+", "", q)
    return q.strip()


# ---------------- Spotify minute commands (50-60) ----------------
# Returns {"action":"spotify","op":..., ...} or None. Precise: only fires on
# Spotify/music/song/track/playlist/podcast context or unambiguous phrases,
# so generic commands (pause listening, close tab, message...) never hijack.
def parse_spotify(c: str):
    def S(op, **kw):
        d = {"action": "spotify", "op": op}; d.update(kw); return d
    # strip trailing context once for query extraction
    ctx = bool(re.search(r"\b(spotify|music|song|songs|track|playlist|podcast|album|artist|lyrics|queue|shuffle|repeat)\b", c))

    # --- PRO variants: natural phrasing + context + settings ---
    if re.search(r"\b(who sings this|who is this artist|what song is this|what is playing|song name)\b", c):
        return S("now_playing")
    if re.search(r"\b(more like this|similar songs|song radio|radio from this song)\b", c):
        return S("radio_song")
    if re.search(r"\b(artist radio|radio from this artist)\b", c):
        return S("radio_artist")
    if re.search(r"\b(smart shuffle|enhance playlist|enhance)\b", c) and ctx:
        return S("smart_shuffle")
    if re.search(r"\b(ai dj|spotify dj|play dj|start dj)\b", c):
        return S("play_query", query="DJ", kind="playlist")
    if re.search(r"\b(ai playlist|create ai playlist)\b", c):
        return S("ai_playlist")
    m = re.match(r"(?:play|open)\s+(?:my\s+)?blend(?:\s+with\s+(.+))?$", c)
    if m:
        return S("blend", query=(m.group(1) or "").strip())
    m = re.search(r"\bsleep timer\s+(\d+)\s*(minute|minutes|min|hour|hours)\b", c)
    if m:
        n=int(m.group(1)); secs=n*3600 if m.group(2).startswith("hour") else n*60
        return S("sleep_timer", seconds=secs)
    settings_ops = [
        (r"\bequalizer\b", "equalizer"), (r"\bprivate session\b", "private_session"),
        (r"\bexplicit (content )?(filter|toggle)\b", "explicit_filter"),
        (r"\bcrossfade\b", "crossfade"), (r"\bgapless\b", "gapless"),
        (r"\bdownload quality\b", "download_quality"), (r"\baudio quality\b", "audio_quality"),
        (r"\bnormalize volume\b", "normalize"), (r"\bautoplay\b", "autoplay_setting"),
    ]
    for pat, op in settings_ops:
        if re.search(pat, c):
            return S(op)
    m = re.match(r"(?:put on|throw on|play me)\s+(?:some\s+)?(.+?)(?:\s+on\s+spotify)?$", c)
    if m and m.group(1).strip() not in ("music", "something"):
        return S("play_query", query=m.group(1).strip(), kind="track")
    m = re.match(r"queue up\s+(.+)$", c)
    if m:
        return S("add_to_queue", query=m.group(1).strip())
    if re.search(r"\bsave this to my playlist\b", c):
        return S("add_to_playlist", name="")
    if re.search(r"\bskip this( song| track)?\b", c):
        return S("next")
    if re.search(r"\bturn it up\b", c):
        return S("volume_up")
    if re.search(r"\bturn it down\b", c):
        return S("volume_down")
    if re.search(r"\b(this song|current track) (lyrics)\b", c):
        return S("lyrics")
    # --- search / play by name (before generic play) ---
    m = re.match(r"(?:search|find|look for)\s+(?:for\s+)?(.+?)(?:\s+on\s+spotify)?$", c)
    if m and ("spotify" in c or re.search(r"\b(song|music|artist|album|playlist|podcast)\b", c)):
        q = re.sub(r"^(song|music|artist|album|playlist|podcast)\s+", "", m.group(1).strip())
        kind = "podcast" if "podcast" in c else "artist" if "artist" in c else "album" if "album" in c else "playlist" if "playlist" in c else "track"
        if q:
            return S("search", query=q, kind=kind)
    m = re.match(r"play\s+(?:the\s+)?(song|track|artist|album|playlist|podcast|audiobook)\s+(.+?)(?:\s+on\s+spotify)?$", c)
    if m and m.group(2).strip() not in ("something", "music"):
        return S("play_query", query=m.group(2).strip(), kind=m.group(1))
    m = re.match(r"play\s+(.+?)\s+by\s+(.+?)(?:\s+on\s+spotify)?$", c)
    if m:
        return S("play_query", query=f"{m.group(1).strip()} {m.group(2).strip()}", kind="track")
    # --- curated playlists ---
    m = re.search(r"\bdaily mix\s*(\d)?\b", c)
    if m and re.search(r"\b(play|open|put on|start)\b", c):
        return S("play_query", query=f"Daily Mix {m.group(1) or '1'}", kind="playlist")
    if re.search(r"\bdiscover weekly\b", c) and re.search(r"\b(play|open|put on|start)\b", c):
        return S("play_query", query="Discover Weekly", kind="playlist")
    if re.search(r"\brelease radar\b", c) and re.search(r"\b(play|open|put on|start)\b", c):
        return S("play_query", query="Release Radar", kind="playlist")
    if re.search(r"\b(on repeat|repeat rewind|your top songs|top songs)\b", c) and re.search(r"\b(play|open)\b", c):
        q = "On Repeat" if "on repeat" in c else "Your Top Songs"
        return S("play_query", query=q, kind="playlist")
    # --- queue ---
    if re.search(r"\badd (this|it|current song|this song) to (the )?queue\b", c):
        return S("queue_current")
    m = re.match(r"(?:add|queue)\s+(.+?)\s+to\s+(?:the\s+)?queue(?:\s+on\s+spotify)?$", c)
    if m:
        return S("add_to_queue", query=m.group(1).strip())
    if re.search(r"\b(open|show|see|view)\b.*\bqueue\b", c) or c in ("queue", "show queue"):
        return S("open_queue")
    if re.search(r"\bclear\b.*\bqueue\b", c):
        return S("clear_queue")
    if re.search(r"\bplay next\b", c):
        return S("play_next")
    # --- playlist add / create ---
    if re.search(r"\badd (this|it) to (my )?(library|liked songs)\b", c):
        return S("like")
    m = re.match(r"add\s+(?:this|it|current song|this song)\s+to\s+(?:my\s+)?(?:playlist\s+)?(.+?)(?:\s+playlist)?$", c)
    if m and "queue" not in c and "liked" not in c:
        return S("add_to_playlist", name=m.group(1).strip())
    if re.search(r"\badd (this|it|this song) to (a |my )?playlist\b", c):
        return S("add_to_playlist", name="")
    m = re.match(r"(?:create|make|new)\s+(?:a\s+)?(?:spotify\s+)?playlist(?:\s+(?:called|named)\s+(.+))?$", c)
    if m:
        return S("create_playlist", name=(m.group(1) or "").strip())
    if re.search(r"\bdownload\b.*\b(playlist|album|song|this)\b", c) or c == "download this playlist":
        return S("download")
    # --- like / save / follow / share ---
    if re.search(r"\b(unlike|dislike|remove from liked|unlike this)\b", c) and ctx:
        return S("unlike")
    if re.search(r"\b(like|love|heart|save)\b.*\b(song|track|this|it)\b", c) and ctx:
        return S("like")
    if re.search(r"\badd (this|it) to (my )?(library|liked songs)\b", c):
        return S("like")
    if re.search(r"\bfollow\b.*\b(artist|this artist|him|her|them)\b", c):
        return S("follow_artist")
    if re.search(r"\b(unfollow)\b.*\bartist\b", c):
        return S("unfollow_artist")
    if re.search(r"\b(share|copy link|copy song link|share this song)\b", c) and ctx:
        return S("share")
    # --- shuffle / repeat ---
    if re.search(r"\bshuffle\b", c):
        if re.search(r"\b(off|disable|stop|no)\b", c):
            return S("shuffle_off")
        if re.search(r"\b(on|enable|start)\b", c):
            return S("shuffle_on")
        return S("shuffle_toggle")
    if re.search(r"\brepeat\b", c) and "on repeat" not in c:
        if re.search(r"\b(one|this song|single|1)\b", c):
            return S("repeat_one")
        if re.search(r"\b(all|playlist|album|everything)\b", c):
            return S("repeat_all")
        if re.search(r"\b(off|disable|stop|no)\b", c):
            return S("repeat_off")
        return S("repeat_toggle")
    # --- seek / replay ---
    m = re.search(r"\b(?:seek|skip|jump|go)\s+(forward|ahead)\s*(?:(\d+)\s*(?:seconds|second|sec))?\b", c)
    if m and ctx or re.match(r"(seek|skip|jump) forward\b", c):
        return S("seek_forward", seconds=int(m.group(2) or 10))
    m = re.search(r"\b(?:seek|skip|jump|go)\s+(back|backward|backwards)\s*(?:(\d+)\s*(?:seconds|second|sec))?\b", c)
    if m and ctx or re.match(r"(seek|skip|jump) back\b", c):
        return S("seek_back", seconds=int(m.group(2) or 10))
    if re.search(r"\b(replay|restart|start over|play again|from the (start|beginning))\b", c) and (ctx or c.startswith(("replay", "restart"))):
        return S("replay")
    # --- volume (spotify-scoped; generic volume handled later otherwise) ---
    m = re.search(r"\b(?:spotify\s+)?volume\s+(?:to\s+)?(\d{1,3})\s*(?:percent|%)?\b", c)
    if m and ("spotify" in c or "percent" in c):
        return S("volume_set", percent=max(0, min(100, int(m.group(1)))))
    if re.search(r"\b(unmute)\b.*\b(spotify|music)\b", c):
        return S("unmute")
    if re.search(r"\bmute\b.*\b(spotify|music)\b", c):
        return S("mute")
    if re.search(r"\b(spotify|music)\b.*\bvolume\b.*\b(up|louder|increase)\b", c) or re.search(r"\bvolume up\b.*\bspotify\b", c):
        return S("volume_up")
    if re.search(r"\b(spotify|music)\b.*\bvolume\b.*\b(down|lower|decrease)\b", c) or re.search(r"\bvolume down\b.*\bspotify\b", c):
        return S("volume_down")
    # --- navigation / pages ---
    nav = [
        (r"\b(open|show|go to|play)\b.*\bliked songs\b", "liked"),
        (r"\b(open|show|go to)\b.*\brecently played\b", "recent"),
        (r"\b(open|show|go to)\b.*\b(charts|top 50|trending)\b", "charts"),
        (r"\b(open|show|go to)\b.*\b(now playing|current song)\b", "now_playing"),
        (r"\b(open|show|go to)\b.*\b(lyrics)\b|\bshow lyrics\b", "lyrics"),
        (r"\b(open|show|go to|connect)\b.*\b(devices|connect|speaker)\b", "devices"),
        (r"\b(full ?screen|expand player|maximize spotify)\b", "fullscreen"),
        (r"\b(mini ?player|picture in picture|pop ?out player)\b", "miniplayer"),
        (r"\b(open|show|go to)\b.*\bspotify home\b|\bspotify home\b", "home"),
        (r"\b(open|show|go to)\b.*\b(your |my )?library\b", "library"),
        (r"\b(open|show|go to)\b.*\b(search bar|search page)\b", "search_nav"),
        (r"\b(open|show|go to)\b.*\b(settings|preferences|crossfade)\b", "settings"),
        (r"\bgo to (the )?artist\b", "go_artist"),
        (r"\bgo to (the )?album\b", "go_album"),
        (r"\b(back|previous page)\b.*\bspotify\b|\bspotify back\b", "back"),
        (r"\b(forward|next page)\b.*\bspotify\b|\bspotify forward\b", "forward"),
        (r"\b(open|show)\b.*\b(podcasts|podcast library)\b", "podcasts"),
        (r"\b(open|show)\b.*\baudiobooks?\b", "audiobooks"),
        (r"\bfilter\b.*\b(playlist|spotify)\b", "filter"),
        (r"\bspotify\b.*\b(shortcuts|help)\b", "help"),
    ]
    for pat, op in nav:
        if re.search(pat, c):
            return S(op)
    # --- podcast speed ---
    m = re.search(r"\b(?:podcast\s+)?(?:playback\s+)?speed\s+(?:to\s+)?(0 5|1|1 25|1 5|2|half|double)\b", c)
    if m and ("podcast" in c or "speed" in c):
        return S("podcast_speed", speed=m.group(1))
    if re.search(r"\b(speed up|faster)\b.*\bpodcast\b", c):
        return S("podcast_speed", speed="faster")
    if re.search(r"\b(slow down|slower)\b.*\bpodcast\b", c):
        return S("podcast_speed", speed="slower")
    # --- core transport (spotify/music context) ---
    if re.search(r"\b(pause|stop)\b.*\b(spotify|music|song|track|podcast)\b", c) or c in ("pause music", "pause song", "pause spotify"):
        return S("pause")
    if re.search(r"\b(resume|unpause|continue)\b.*\b(spotify|music|song|podcast)?\b", c) and ctx:
        return S("resume")
    if re.search(r"\b(next|skip)\b.*\b(song|track)\b", c) or c in ("next song", "skip song", "next track"):
        return S("next")
    if re.search(r"\b(previous|prev|last)\b.*\b(song|track)\b", c) or c in ("previous song", "prev song"):
        return S("previous")
    if re.search(r"\bplay\b.*\b(something|music|song|songs|track)\b", c) and "spotify" in c or c in ("play music", "play something good"):
        return S("play_something")
    if c in ("play spotify", "resume spotify", "play", "resume music"):
        return S("play")
    if re.search(r"\btoggle\b.*\b(spotify|music|play)\b", c):
        return S("toggle")
    return None


def parse_command(cmd: str) -> dict:
    """Map a command string to an action dict. Unknown -> {'action': 'handoff'}."""
    c = fix_words(normalise(cmd))
    if not c:
        return {"action": "none"}
    # Meta: talking ABOUT Draiks sending things -> answer locally, never forward.
    if re.search(r"\b(why|what for)\b.*\b(send|sending|sent)\b.*\barthur\b", c) \
            or re.search(r"\b(do not|dont|never|stop)\b.*\bsend\b.*\b(arthur|other)\b", c):
        return {"action": "chat", "topic": "meta_send"}
    # Negated fragments ("do not let him sleep") must never trigger the action.
    if re.search(r"\b(do not|dont|never)\b.*\b(sleep|lock|open|close|send)\b", c):
        return {"action": "none"}
    # Connectivity status: answered locally, online or offline.
    if re.search(r"\b(are you|are we|is draiks|is the internet|internet|connection)\b.*\b(online|offline|connected|working)\b", c) \
            or re.search(r"\b(online or offline|offline or online|check (the )?(internet|connection)|internet status|connection status)\b", c):
        return {"action": "connectivity_status"}
    # Presence: minute check-ins answered locally, never handoff.
    if re.search(r"\b(can you hear me|you there|are you there|are you awake|are you listening|do you hear me|hello draiks)\b", c) or c in ("you there", "hear me"):
        return {"action": "chat", "topic": "presence"}
    # Sign-in / account help: escalate to Arthur explicitly, never ignore.
    if re.search(r"\b(sign in|log in|login|sign up|password|otp|verification code)\b", c):
        return {"action": "handoff", "text": c}
    # Spotify minute commands (50-60) before generic media/pause handling.
    _spot = parse_spotify(c)
    if _spot:
        return _spot
    # Media control BEFORE generic pause: "pause spotify" is not pause-listening.
    if re.search(r"\b(pause|stop)\b.*\b(spotify|music|song|track)\b", c) or c in ("pause music", "pause song"):
        return {"action": "media", "value": "pause"}
    if re.search(r"\b(resume|play)\b.*\b(spotify|music|song|track)\b", c) and "something" not in c:
        return {"action": "media", "value": "play"}
    if re.search(r"\b(next|skip)\b.*\b(song|track)\b", c) or c == "next":
        return {"action": "media", "value": "next"}
    if re.search(r"\b(previous|prev|last)\b.*\b(song|track)\b", c):
        return {"action": "media", "value": "previous"}
    # Voice timer: "set a timer for 5 minutes" / "remind me in 10 minutes"
    m = re.search(r"\b(?:timer|remind me|alarm)\b.*?(\d+)\s*(second|seconds|minute|minutes|min|hour|hours)\b", c)
    if m:
        n = int(m.group(1)); unit = m.group(2)
        secs = n if unit.startswith("second") else n * 3600 if unit.startswith("hour") else n * 60
        return {"action": "timer", "seconds": secs}
    if re.search(r"\b(stop listening|pause|standby|be quiet)\b", c) or c == "go to sleep":
        return {"action": "pause"}
    if re.match(r"(resume|start listening|wake up|listen again)\b", c):
        return {"action": "resume"}
    # Lock/sleep ONLY with an explicit PC object; bare "let him sleep" is a fragment.
    if re.search(r"\block\b.*\b(pc|computer|screen|windows)\b", c):
        return {"action": "lock", "confirm": True}
    if re.search(r"\b(sleep|hibernate)\b.*\b(pc|computer|windows|system)\b", c) \
            or re.search(r"\bput\b.*\b(pc|computer)\b.*\bto sleep\b", c):
        return {"action": "sleep_pc", "confirm": True}
    if re.search(r"\b(sleep|lock)\b", c) and len(c.split()) <= 5:
        return {"action": "none"}  # fragment mentioning sleep/lock, no PC object
    if "volume" in c or "sound" in c or "mute" in c:
        if "mute" in c or "unmute" in c:
            return {"action": "volume", "value": "mute"}
        if re.search(r"\b(up|increase|louder|raise|higher)\b", c):
            return {"action": "volume", "value": "up"}
        if re.search(r"\b(down|decrease|lower|quieter|reduce)\b", c):
            return {"action": "volume", "value": "down"}
    if re.search(r"\bwhat.*\btime\b|\btime\b.*\bnow\b|^time$", c):
        return {"action": "time"}
    if re.search(r"\bwhat.*\b(date|day)\b|\btoday'?s date\b", c):
        return {"action": "date"}
    if "spotify" in c and re.search(r"\b(play|please|something|music|song|songs|track)\b", c) \
            and not re.search(r"\b(close|quit|exit|kill|stop)\b", c):
        return {"action": "play_spotify"}
    if re.search(r"\bplay\b.*\b(music|something|song|songs)\b", c):
        return {"action": "play_spotify"}
    # Messaging: "message Tharsith on WhatsApp saying hi bro"
    m = re.match(r"(?:message|text|send a message to|send message to)\s+(.+?)\s+(?:on|in|via)\s+(whatsapp|discord)\s+(?:saying|that)\s+(.+)", c)
    if m and m.group(1).strip() in ("arthur", "author"):
        return {"action": "dictate", "app": "arthur", "text": m.group(3).strip(), "send": True}
    if m:
        return {"action": "send_message", "name": fix_contact(m.group(1)),
                "app": m.group(2), "text": m.group(3).strip()}
    m = re.match(r"(?:message|text)\s+(.+?)\s+(?:saying|that)\s+(.+)", c)
    if m and m.group(1).strip() in ("arthur", "author"):
        return {"action": "dictate", "app": "arthur", "text": m.group(2).strip(), "send": True}
    if m:
        return {"action": "send_message", "name": fix_contact(m.group(1)),
                "app": "whatsapp", "text": m.group(2).strip()}
    m = re.match(r"send\s+(.+?)\s+to\s+(.+?)\s+(?:on|in|via)\s+(whatsapp|discord)$", c)
    if m:
        return {"action": "send_message", "name": fix_contact(m.group(2)),
                "app": m.group(3), "text": m.group(1).strip()}
    m = re.match(r"(?:message|text)\s+(?:arthur|author)\s+(.+)", c)
    if m and not re.search(r"\b(on|in|via)\s+(whatsapp|discord)\b", c):
        return {"action": "dictate", "app": "arthur", "text": m.group(1).strip(), "send": True}
    # Message Arthur himself: "ask Arthur is anything pending" / "send a message to author stating ..."
    m = re.match(r"(?:ask|tell|message)\s+(?:arthur|author)\s+(?:that\s+|saying\s+)?(.+)", c)
    if m:
        return {"action": "dictate", "app": "arthur", "text": m.group(1).strip(), "send": True}
    m = re.match(r"send a message to\s+(?:arthur|author)\s+(?:stating|saying|that)\s+(.+)", c)
    if m:
        return {"action": "dictate", "app": "arthur", "text": m.group(1).strip(), "send": True}
    m = re.match(r"(?:type|write|dictate)\s+(.+?)\s+(?:in|into|on)\s+(?:arthur|author)(?: chat)?(\s+and send)?$", c)
    if m:
        return {"action": "dictate", "app": "arthur", "text": m.group(1).strip(),
                "send": bool(m.group(2))}
    # "message tharsith on whatsapp hi bro" (no "saying")
    m = re.match(r"(?:message|text)\s+(\S+)\s+(?:on|in|via)\s+(whatsapp|discord)\s+(.+)", c)
    if m:
        return {"action": "send_message", "name": fix_contact(m.group(1)),
                "app": m.group(2), "text": m.group(3).strip()}
    # Dictation into AI chat boxes: "type hello in Claude and send" / "ask ChatGPT ..."
    m = re.match(r"(?:type|write|dictate)\s+(.+?)\s+(?:in|into|on)\s+(claude|chatgpt|cloud|chagipity)(\s+and send)?$", c)
    if m:
        return {"action": "dictate", "app": fix_app_name(m.group(2)),
                "text": m.group(1).strip(), "send": bool(m.group(3))}
    m = re.match(r"ask\s+(claude|chatgpt|cloud|chagipity)\s+(.+)", c)
    if m:
        return {"action": "dictate", "app": fix_app_name(m.group(1)),
                "text": m.group(2).strip(), "send": True}
    # Questions / search: mini-Arthur routing
    m = re.match(r"(?:search|google|look up)\s+(?:for\s+)?(.+)", c)
    if m and " on " not in c:
        query = clean_search_query(m.group(1))
        if len(meaningful_words(query)) >= 2:
            return {"action": "web_search", "site": "google", "query": query}
        return {"action": "none"}  # fragment search ("google emf", "search up")
    m = re.match(r"ask\s+(google)\s+(.+)", c)
    if m:
        query = clean_search_query(m.group(2))
        if len(meaningful_words(query)) >= 2:
            return {"action": "web_search", "site": "google", "query": query}
        return {"action": "none"}
    # Chit-chat questions stay local, never routed to Arthur.
    if re.match(r"(how are you|whats up|what is up|who are you|how is it going)\b", c):
        topic = "identity" if c.startswith("who are you") else "how_are_you"
        return {"action": "chat", "topic": topic}
    # General question -> Arthur answers (Draiks is mini-Arthur, Arthur is the brain).
    # Real questions only: lone "what"/fragments are ignored, never forwarded.
    words = c.split()
    is_question = (
        (re.match(r"(what|who|when|where|why|how)\b", c) and len(words) >= 3
         and len(meaningful_words(c)) >= 2)
        or (re.match(r"(explain|define)\b", c) and len(words) >= 2
            and len(meaningful_words(c)) >= 1)
        or (re.match(r"tell me about\b", c) and len(words) >= 4))
    if re.match(r"(what|who|when|where|why|how|explain|define|tell me about)\b", c) and not is_question:
        return {"action": "none"}
    if is_question and not re.search(r"\b(time|date|day)\b", c):
        if re.search(r"\b(brief|briefly|short|quick|in short)\b", c):
            text = c + " Answer briefly and friendly, bro style."
        elif re.search(r"\b(detail|detailed|deeply|full)\b", c):
            text = c + " Answer in detail, friendly bro style, with examples."
        else:
            text = c + " Answer knowledgeably and friendly, bro style."
        return {"action": "dictate", "app": "arthur", "text": text, "send": True}
    # Websites in Brave: "open YouTube", "go to github.com", "search lofi on YouTube"
    m = re.match(r"search\s+(?:for\s+)?(.+?)\s+on\s+(youtube|google|gmail|github)$", c)
    if m:
        query = clean_search_query(m.group(1))
        if len(meaningful_words(query)) >= 2:
            return {"action": "web_search", "site": m.group(2), "query": query}
        return {"action": "none"}
    m = re.match(r"(?:open|go to|visit)\s+(?:website\s+)?([a-z0-9-]+)[\s.](com|in|org|net|io|ai|co)$", c)
    if m:
        return {"action": "open_site", "url": f"https://{m.group(1)}.{m.group(2)}"}
    if "access for sure" in c:
        return {"action": "confirm_access"}
    m = re.search(r"\b(open|launch|start|play)\b\s+(?:up\s+)?(.+)", c)
    if m:
        target = m.group(2).strip()
        target = re.sub(r"\s+(?:in|on|via)\s+(?:brave|browser|bravee)$", "", target).strip()
        target = re.sub(r"\b(please|for me|the app|app)\b", "", target).strip()
        file_m = re.match(r"(?:the\s+)?(file|folder|document)\s+(?:named\s+|called\s+)?(.+)", target)
        if file_m:
            return {"action": "open_file", "query": file_m.group(2).strip()}
        for alias, app in APP_ALIASES.items():
            if alias in target:
                return {"action": "open_app", "app": app}
        return {"action": "open_generic", "target": fix_app_name(target)}
    if re.search(r"\bclose\b.*\btabs?\b", c):
        scope = "all" if re.search(r"\ball\b", c) else "current"
        return {"action": "close_tab", "scope": scope}
    m = re.search(r"\b(close|quit|exit|kill)\b\s+(.+)", c)
    if m:
        target = m.group(2).strip()
        for alias, app in APP_ALIASES.items():
            if alias in target:
                return {"action": "close_app", "app": app}
        return {"action": "close_generic", "target": fix_app_name(target)}
    # Chit-chat / yap mode
    chat_patterns = [
        (r"how are you|how is it going|whats up|what is up", "how_are_you"),
        (r"tell me a joke|make me laugh|joke", "joke"),
        (r"i am bored|so bored|bored", "bored"),
        (r"i am tired|so tired|sleepy|exhausted", "tired"),
        (r"exam|stressed|stress|nervous|scared", "exam"),
        (r"motivate me|motivation|give up", "motivate"),
        (r"^(thank you|thanks)( so much| a lot| bro| partner)?$", "thanks"),
        (r"good morning", "morning"),
        (r"good night", "night"),
        (r"i am hungry|hungry", "hungry"),
        (r"i am sad|feeling down|depressed", "sad"),
        (r"i am happy|feeling good|great day", "happy"),
        (r"who are you|your name", "identity"),
        (r"are you alive|are you real|are you human", "alive"),
        (r"do you like me|love you|best friend", "like"),
        (r"tell me something|say something|talk to me|chit chat|yap", "yap"),
        (r"sing|song for me", "sing"),
        (r"^(bye|goodbye|see you later|see you tomorrow)$", "bye"),
    ]
    for pattern, topic in chat_patterns:
        if re.search(rf"\b({pattern})\b", c):
            return {"action": "chat", "topic": topic}
    if re.search(r"\b(hello|hi|hey|yo)\b", c):
        return {"action": "greet"}
    if re.search(r"\b(who are you|your name)\b", c):
        return {"action": "identity"}
    return {"action": "handoff", "text": c}


# ---------------- Offline / online gating ----------------
# Actions that cannot work without internet. Everything else (open/close
# desktop apps incl. Spotify, open files, volume, time/date, lock/sleep,
# pause/resume, chit-chat, wake + voice verification, local STT) is offline-safe.
ONLINE_ONLY_ACTIONS = {"web_search", "open_site", "send_message", "dictate"}
ONLINE_SPOTIFY_OPS = {"search", "play_query", "add_to_queue", "add_to_playlist", "create_playlist", "download", "follow_artist", "share"}

# open_generic targets that are actually websites in Brave (mirror of SITES
# in draiks.py); opening these needs internet, opening local apps does not.
ONLINE_SITE_TARGETS = {
    "youtube", "gmail", "github", "google", "instagram", "reddit", "twitter",
    "x", "linkedin web", "grok", "chatgpt web", "claude web", "spotify web",
    "whatsapp web", "discord web", "drive", "google drive", "maps",
    "google maps", "amazon", "flipkart", "netflix",
}


def requires_internet(action: dict, site_targets=None) -> bool:
    """True if this parsed action needs internet and must be gated offline."""
    kind = action.get("action")
    if kind in ONLINE_ONLY_ACTIONS:
        return True
    if kind == "spotify":
        return action.get("op") in ONLINE_SPOTIFY_OPS
    if kind == "open_app" and action.get("app") == "arthur":
        return True  # Arthur chat is a web app in Brave
    if kind == "open_generic":
        targets = site_targets if site_targets is not None else ONLINE_SITE_TARGETS
        return (action.get("target") or "").strip().lower() in targets
    return False


def offline_blocked_reply(action: dict) -> str:
    """Arthur Morgan spoken line when an online-only action is tried offline."""
    kind = action.get("action")
    if kind == "web_search":
        return "We're offline, partner. Can't reach Google right now. Files and apps still work fine."
    if kind == "open_site" or kind == "open_generic":
        return "We're offline, partner. That site won't load. Local apps and files still work."
    if kind == "send_message":
        app = action.get("app", "that app")
        return f"We're offline, partner. Can't send on {app} till the internet's back."
    if kind == "dictate":
        app = action.get("app", "arthur")
        who = "Arthur" if app == "arthur" else app
        return f"We're offline, partner. Can't reach {who} right now. Ask me again when we're back online."
    if kind == "open_app":
        return "We're offline, partner. Arthur chat needs internet. Everything local still works."
    return "We're offline, partner. That needs internet. Local apps and files still work fine."
