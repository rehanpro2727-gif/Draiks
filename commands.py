"""Wake-name detection + command parsing for Coco. Pure functions, unit-testable."""
import difflib
import re

WAKE_VARIANTS = {
    "coco", "koco", "cocoa", "koko", "cocco", "coko", "cocoo", "gogo", "coco s",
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


# Whisper mishearings -> real app names (from Rehan's live log 2026-12-17)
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


# Rehan's common words as Whisper mishears them -> intended word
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
    "emr": "emf", "e m f": "emf", "koco": "coco", "cocoa": "coco",
    "bro code": "bro code", "say less": "say less",
    "off line": "offline", "on line": "online", "off-line": "offline",
    "refine his tears": "refine his ears", "refine tears": "refine ears",
    "rithoo": "rithu", "rehaan": "rehan", "mohamed": "rehan", 
    "cue": "queue", "play list": "playlist", "spotfy": "spotify",
    "shuffel": "shuffle", "lyriks": "lyrics", "pod cast": "podcast",
    "whats app": "whatsapp", "whatsappp": "whatsapp", "archieve": "archive",
    "stared messages": "starred messages", "disapearing": "disappearing",
    "broad cast": "broadcast", "voice massage": "voice message",
    "book mark": "bookmark", "down loads": "downloads", "extenshuns": "extensions",
    "capshuns": "captions", "sub titles": "subtitles", "theater": "theatre",
    "privet": "private", "in cognito": "incognito", "full screen": "fullscreen",
    "mini player": "miniplayer", "watch latter": "watch later", "sub scribe": "subscribe",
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
    return len(tok) >= 3 and difflib.SequenceMatcher(None, tok, "coco").ratio() >= 0.67


def extract_command(text: str):
    """Return command text after the wake name, '' if wake only, None if no wake."""
    toks = normalise(text).split()
    for i, tok in enumerate(toks[:2]):  # wake name at start ("hey Coco" ok); mid-sentence mentions ignored
        if _is_wake_token(tok):
            return " ".join(toks[i + 1:])
    return None


# Descriptive/complaint speech guard (2026-12-18 loop incident): Rehan dictating
# to Arthur "Coco opens YouTube fullscreen, after that he opens a new tab and
# types F/K, repeating again and again, fix him" was executed as commands.
_DESCRIPTIVE = [
    r"\bcoco is\b", r"\bhe (is|opens|opened|types|typed|presses|pressed|keeps|wants|does|did|repeats|repeating)\b",
    r"\bafter that he\b", r"\bagain and again\b", r"\brepeating (that|this|the)\b",
    r"\bfix him\b", r"\bterminate (that|this|the) process\b", r"\bhe just\b",
    r"\btypes? [fk]\b", r"\bpressing [fk]\b", r"\bworking fine and he\b",
    r"\bi don t know what he\b", r"\bjust once\b.*\bbut he\b",
]
def is_descriptive_speech(text: str) -> bool:
    t = normalise(text)
    return any(re.search(pat, t) for pat in _DESCRIPTIVE)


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


# ---------------- WhatsApp minute commands (elite, Spotify-style) ----------------
# Returns {"action":"whatsapp","op":..., ...} or None. Fires only on WhatsApp
# context or unambiguous chat phrases, so Spotify/media/timer/question routing
# never hijack. Destructive / calling / posting ops carry confirm=True; the
# executor asks "say Coco, yes" before doing anything. Training note: parse
# only -- no messages are sent and no chats are opened by the test suite.
def parse_whatsapp(c: str):
    def W(op, **kw):
        d = {"action": "whatsapp", "op": op}; d.update(kw); return d
    wa = "whatsapp" in c
    if "discord" in c and not wa:
        return None
    if re.search(r"\b(spotify|song|track|playlist|podcast)\b", c) and not wa:
        return None
    if c in ("open whatsapp", "close whatsapp", "launch whatsapp", "start whatsapp",
             "quit whatsapp", "exit whatsapp"):
        return None  # generic open/close app handling owns these
    # Author/Arthur guard: never WhatsApp-message Arthur.
    if re.search(r"\b(message|text|reply to)\s+(arthur|author)\b", c):
        return None
    chat_ctx = wa or bool(re.search(r"\b(chat|chats|message|messages|status|group|broadcast|channel|community|communities)\b", c))

    # ---- messaging: message/text/reply <name> [on whatsapp] saying <text> ----
    m = re.match(r"(?:message|text|send a message to|send message to|ping)\s+(.+?)\s+(?:on|in|via)\s+whatsapp\s+(?:saying|that)\s+(.+)", c)
    if m:
        return W("message", name=fix_contact(m.group(1)), text=m.group(2).strip())
    m = re.match(r"(?:reply to|respond to)\s+(.+?)(?:\s+(?:on|in)\s+whatsapp)?\s+(?:saying|that|with)\s+(.+)", c)
    if m and m.group(1).strip() not in ("this", "that", "the last message", "last message"):
        return W("reply", name=fix_contact(m.group(1)), text=m.group(2).strip())
    if re.match(r"(?:reply|respond)(?:\s+to\s+(?:this|that|the last message|last message))?\s+(?:saying|that|with)\s+(.+)", c):
        mm = re.match(r"(?:reply|respond)(?:\s+to\s+(?:this|that|the last message|last message))?\s+(?:saying|that|with)\s+(.+)", c)
        return W("reply_current", text=mm.group(1).strip())
    m = re.match(r"send\s+(.+?)\s+to\s+(.+?)\s+(?:on|in|via)\s+whatsapp$", c)
    if m and not re.search(r"\b(photo|picture|image|document|file|video|location|contact|poll|sticker|gif|voice note|audio)\b", m.group(1)):
        return W("message", name=fix_contact(m.group(2)), text=m.group(1).strip())
    m = re.match(r"(?:message|text)\s+(.+?)\s+(?:saying|that)\s+(.+)", c)
    if m:
        return W("message", name=fix_contact(m.group(1)), text=m.group(2).strip())
    m = re.match(r"(?:message|text)\s+(\S+)\s+(?:on|in|via)\s+whatsapp\s+(.+)", c)
    if m:
        return W("message", name=fix_contact(m.group(1)), text=m.group(2).strip())

    # ---- calls (confirm first, always) ----
    m = re.match(r"(?:video call|call on video|facetime)\s+(.+?)(?:\s+on\s+whatsapp)?$", c)
    if m and (wa or "video" in c):
        return W("video_call", name=fix_contact(m.group(1)), confirm=True)
    m = re.match(r"(?:voice call|audio call|call)\s+(.+?)(?:\s+on\s+whatsapp)?$", c)
    if m and (wa or re.match(r"(voice call|audio call)\b", c) or len(m.group(1).split()) <= 3):
        if m.group(1).strip() not in ("arthur", "author"):
            return W("voice_call", name=fix_contact(m.group(1)), confirm=True)
    if re.search(r"\b(end|hang up|decline|reject)\b.*\b(call)\b", c) and chat_ctx:
        return W("end_call")

    # ---- voice note (guidance; never auto-records/sends) ----
    m = re.match(r"(?:send|record)\s+(?:a\s+)?(?:voice note|voice message|audio message)\s+to\s+(.+?)(?:\s+on\s+whatsapp)?$", c)
    if m:
        return W("voice_note", name=fix_contact(m.group(1)))
    if re.search(r"\b(voice note|voice message)\b", c) and chat_ctx:
        return W("voice_note", name="")

    # ---- search chats / messages / within chat ----
    m = re.match(r"search\s+(?:in\s+)?(?:the\s+)?chat\s+with\s+(.+?)\s+for\s+(.+)", c)
    if m:
        return W("search_in_chat", name=fix_contact(m.group(1)), query=m.group(2).strip())
    m = re.match(r"search\s+(?:for\s+)?(.+?)\s+in\s+(?:this\s+)?chat$", c)
    if m:
        return W("search_in_chat", name="", query=m.group(1).strip())
    m = re.match(r"(?:search|find)\s+(?:whatsapp\s+)?(?:chats?|messages?|conversations?)\s+(?:for\s+)?(.+)", c)
    if m:
        return W("search_chats", query=m.group(1).strip())
    m = re.match(r"(?:search|find)\s+(?:for\s+)?(.+?)\s+(?:on|in)\s+whatsapp$", c)
    if m:
        return W("search_chats", query=m.group(1).strip())
    if re.search(r"\b(search|find)\b.*\bwhatsapp\b", c) or (wa and re.match(r"(search|find)\b", c)):
        q = re.sub(r".*?\b(?:search|find)\b\s*(?:for\s+)?", "", c)
        q = re.sub(r"\s+(on|in)\s+whatsapp$", "", q).replace("whatsapp", "").strip()
        return W("search_chats", query=q)
    m = re.search(r"\bjump to (?:date\s+)?(.+)", c)
    if m and chat_ctx:
        return W("jump_to_date", query=m.group(1).strip())

    # ---- create: new chat/group/broadcast/community/channel ----
    m = re.match(r"(?:create|make|start|new)\s+(?:a\s+)?(?:new\s+)?(?:whatsapp\s+)?group(?:\s+(?:called|named)\s+(.+?))?(?:\s+on\s+whatsapp)?$", c)
    if m and (wa or "group" in c):
        return W("new_group", name=(m.group(1) or "").strip())
    m = re.match(r"(?:create|make|start|new)\s+(?:a\s+)?(?:new\s+)?broadcast(?:\s+list)?(?:\s+(?:called|named)\s+(.+?))?(?:\s+on\s+whatsapp)?$", c)
    if m:
        return W("new_broadcast", name=(m.group(1) or "").strip())
    m = re.match(r"(?:create|make|start|new)\s+(?:a\s+)?(?:new\s+)?community(?:\s+(?:called|named)\s+(.+?))?(?:\s+on\s+whatsapp)?$", c)
    if m:
        return W("new_community", name=(m.group(1) or "").strip())
    m = re.match(r"(?:create|make|start|new)\s+(?:a\s+)?(?:new\s+)?channel(?:\s+(?:called|named)\s+(.+?))?(?:\s+on\s+whatsapp)?$", c)
    if m and chat_ctx:
        return W("new_channel", name=(m.group(1) or "").strip())
    if re.search(r"\b(new chat|start a chat|start new chat|compose)\b", c) and (wa or "chat" in c):
        return W("new_chat")
    m = re.match(r"(?:follow|join)\s+(?:the\s+)?(.+?)\s+channel(?:\s+on\s+whatsapp)?$", c)
    if m:
        return W("follow_channel", name=m.group(1).strip(), confirm=True)
    if re.search(r"\b(open|show|go to)\b.*\bchannels?\b", c) and chat_ctx:
        return W("channels")
    if re.search(r"\b(open|show|go to)\b.*\bcommunities\b", c) and chat_ctx:
        return W("communities")

    # ---- status ----
    m = re.match(r"(?:post|put|add|upload)\s+(?:a\s+)?(?:whatsapp\s+)?status\s+(?:saying|that|with text)\s+(.+)", c)
    if m:
        return W("post_status", text=m.group(1).strip(), confirm=True)
    if re.search(r"\b(post|add|upload|put)\b.*\bstatus\b", c) and chat_ctx:
        return W("post_status", text="", confirm=True)
    m = re.match(r"(?:view|check|see|open)\s+(.+?)(?:s)?\s+status(?:\s+on\s+whatsapp)?$", c)
    if m and m.group(1).strip() not in ("my", "the", "whatsapp"):
        return W("view_status", name=fix_contact(m.group(1)))
    if re.search(r"\b(open|show|view|check|go to)\b.*\bstatus\b", c) and chat_ctx:
        return W("status")

    # ---- chat management named/current: archive/mute/pin/star/unread/lock ----
    def named(op, verbs, confirm=False):
        for v in verbs:
            m = re.match(rf"{v}\s+(?:the\s+)?chat\s+with\s+(.+?)(?:\s+on\s+whatsapp)?$", c)
            if m:
                return W(op, name=fix_contact(m.group(1)), confirm=confirm) if confirm else W(op, name=fix_contact(m.group(1)))
            m = re.match(rf"{v}\s+(.+?)(?:\s+chat)?\s+on\s+whatsapp$", c)
            if m and m.group(1).strip() not in ("this", "the"):
                return W(op, name=fix_contact(m.group(1)), confirm=confirm) if confirm else W(op, name=fix_contact(m.group(1)))
            m = re.match(rf"{v}\s+(.+?)\s+chat$", c)
            if m and m.group(1).strip() not in ("this", "the", "a", "new"):
                return W(op, name=fix_contact(m.group(1)), confirm=confirm) if confirm else W(op, name=fix_contact(m.group(1)))
        return None
    dur = ""
    dm = re.search(r"\bfor\s+(8 hours|1 week|one week|always|1 hour|one hour)\b", c)
    if dm:
        dur = dm.group(1)
    m = re.match(r"mark\s+(?:the\s+)?chat\s+with\s+(.+?)\s+as\s+(unread|read)$", c)
    if m:
        return W("mark_unread" if m.group(2) == "unread" else "mark_read", name=fix_contact(m.group(1)))
    m = re.match(r"mark\s+(?:this\s+)?chat\s+as\s+(unread|read)$", c)
    if m:
        return W("mark_unread" if m.group(1) == "unread" else "mark_read", name="")
    for op, verbs in [("unarchive_chat", ["unarchive"]), ("archive_chat", ["archive"]),
                      ("unmute_chat", ["unmute"]), ("mute_chat", ["mute", "silence"]),
                      ("unpin_chat", ["unpin"]), ("pin_chat", ["pin"]),
                      ("mark_unread", ["mark as unread", "mark unread"]),
                      ("mark_read", ["mark as read", "mark read"]),
                      ("lock_chat", ["lock"]), ("unlock_chat", ["unlock"])]:
        r = named(op, verbs)
        if r:
            if dur:
                r["duration"] = dur
            return r
        for v in verbs:
            if re.match(rf"{v}\s+(this\s+)?chat\b", c) or (wa and re.match(rf"{v}\b", c) and "chat" in c):
                return W(op, name="", **({"duration": dur} if dur else {}))
    if re.search(r"\b(open|show|go to)\b.*\barchived chats?\b", c) or c in ("archived chats", "open archived"):
        return W("archived_chats")
    if re.search(r"\b(open|show|go to)\b.*\blocked chats?\b", c) or c == "locked chats":
        return W("locked_chats")
    if re.search(r"\b(open|show|go to|view)\b.*\bstarred messages?\b", c) or c == "starred messages":
        return W("starred_messages")
    if re.search(r"\bstar\s+(?:this|the last|last|the)\s+message\b", c):
        return W("star_message")
    if re.search(r"\bunstar\s+(?:this|the last|last|the)\s+message\b", c):
        return W("unstar_message")

    # ---- destructive: delete/clear/exit/block/report (confirm first) ----
    r = named("delete_chat", ["delete"], confirm=True)
    if r:
        return r
    if re.search(r"\bdelete\s+(this\s+)?chat\b", c):
        return W("delete_chat", name="", confirm=True)
    r = named("clear_chat", ["clear"], confirm=True)
    if r:
        return r
    if re.search(r"\bclear\s+(this\s+)?chat\b", c):
        return W("clear_chat", name="", confirm=True)
    m = re.match(r"(?:exit|leave)\s+(?:the\s+)?(.+?)\s+group(?:\s+on\s+whatsapp)?$", c)
    if m:
        return W("exit_group", name=m.group(1).strip(), confirm=True)
    if re.search(r"\b(exit|leave)\s+(this\s+)?group\b", c):
        return W("exit_group", name="", confirm=True)
    m = re.match(r"(?:block|report)\s+(.+?)(?:\s+on\s+whatsapp)?$", c)
    if m and (wa or "block" in c or "report" in c) and chat_ctx:
        op = "block_contact" if c.startswith("block") else "report_contact"
        return W(op, name=fix_contact(m.group(1)), confirm=True)
    m = re.match(r"unblock\s+(.+?)(?:\s+on\s+whatsapp)?$", c)
    if m and chat_ctx:
        return W("unblock_contact", name=fix_contact(m.group(1)), confirm=True)
    if re.search(r"\bdelete\s+(?:this|the last|last|the)\s+message\b", c) or re.search(r"\bdelete for everyone\b", c):
        return W("delete_message", confirm=True)
    m = re.match(r"edit\s+(?:this|the|last)\s+message\s+(?:to|saying)\s+(.+)", c)
    if m:
        return W("edit_message", text=m.group(1).strip())
    if re.search(r"\bedit\s+(?:this|the last|last|the)\s+message\b", c):
        return W("edit_message", text="")

    # ---- message actions: react/forward/copy/download ----
    m = re.search(r"\breact\s+(?:to\s+(?:this|the last|last|the)\s+message\s+)?with\s+(?:a\s+)?(heart|love|like|thumbs up|laugh|haha|sad|cry|wow|surprised|pray|folded hands|fire)\b", c)
    if m:
        return W("react", emoji=m.group(1))
    if re.search(r"\breact\b.*\bmessage\b", c) and chat_ctx:
        return W("react", emoji="")
    m = re.match(r"forward\s+(?:this|the|last)\s+message\s+to\s+(.+?)(?:\s+on\s+whatsapp)?$", c)
    if m:
        return W("forward_message", name=fix_contact(m.group(1)), confirm=True)
    if re.search(r"\bforward\s+(?:this|the last|last|the)\s+message\b", c):
        return W("forward_message", name="", confirm=True)
    if re.search(r"\bcopy\s+(?:this|the last|last|the)\s+message\b", c):
        return W("copy_message")
    m = re.match(r"download\s+(?:the\s+)?(photo|picture|image|video|document|file|media|audio)(?:\s+from\s+(.+?))?(?:\s+on\s+whatsapp)?$", c)
    if m and chat_ctx:
        return W("download_media", kind=m.group(1), name=fix_contact(m.group(2)) if m.group(2) else "")

    # ---- attach / send media (confirm; picker guidance, never blind-send) ----
    m = re.match(r"(?:send|attach|share)\s+(?:a\s+|an\s+|my\s+|the\s+)?(camera photo|photo|picture|image|document|file|video|camera|location|contact|poll|sticker|gif|emoji)(?:\s+to\s+(.+?))?(?:\s+on\s+whatsapp)?$", c)
    if m and (wa or chat_ctx or m.group(2)):
        return W("attach", kind=m.group(1), name=fix_contact(m.group(2)) if m.group(2) else "", confirm=True)
    if re.search(r"\b(open|show)\b.*\b(emoji|gif|sticker)s?\b", c) and chat_ctx:
        kind = "gif" if "gif" in c else "sticker" if "sticker" in c else "emoji"
        return W("attach", kind=kind, name="")

    # ---- disappearing messages ----
    if "disappearing" in c and chat_ctx:
        dm2 = re.search(r"\b(24 hours|7 days|90 days|off|on)\b", c)
        return W("disappearing_messages", duration=dm2.group(1) if dm2 else "")

    # ---- filters / navigation ----
    if re.search(r"\b(unread)\b.*\b(filter|chats?|messages?)\b|\bfilter\b.*\bunread\b|\bshow unread\b", c) and chat_ctx:
        return W("filter_unread")
    if re.search(r"\b(groups?)\b.*\bfilter\b|\bfilter\b.*\bgroups?\b|\bshow groups\b", c) and chat_ctx:
        return W("filter_groups")
    if re.search(r"\b(next|down)\s+chat\b|\bchat\s+down\b", c):
        return W("chat_next")
    if re.search(r"\b(previous|prev|up)\s+chat\b|\bchat\s+up\b", c):
        return W("chat_previous")
    if re.search(r"\bclose\s+(this\s+|whatsapp\s+)?chat\b", c):
        return W("close_chat")
    if re.search(r"\b(scroll|go)\s+(up|down)\b.*\b(chat|messages?|whatsapp)\b", c):
        return W("scroll_down" if "down" in c else "scroll_up")

    # ---- settings family (WhatsApp context required) ----
    if wa:
        sections = [
            (r"\blinked devices?\b", "linked_devices"),
            (r"\bprivacy\b", "privacy_settings"),
            (r"\bnotifications?\b", "notification_settings"),
            (r"\bwallpaper\b", "wallpaper_settings"),
            (r"\bchat backup\b|\bbackup\b", "chat_backup"),
            (r"\bstorage\b", "storage_settings"),
            (r"\bdark mode\b|\btheme\b", "dark_mode"),
            (r"\bprofile (photo|picture)\b", "profile_photo"),
            (r"\bprofile\b", "profile"),
            (r"\bsettings\b|\bpreferences\b", "settings"),
            (r"\bkeyboard shortcuts?\b|\bshortcuts?\b.*\bhelp\b|\bhelp\b.*\bshortcuts?\b", "shortcuts_help"),
        ]
        for pat, op in sections:
            if re.search(pat, c):
                return W(op)
        if re.search(r"\bzoom\s+in\b|\bbigger text\b", c):
            return W("zoom_in")
        if re.search(r"\bzoom\s+out\b|\bsmaller text\b", c):
            return W("zoom_out")
        if re.search(r"\bzoom\s+reset\b|\breset zoom\b|\bnormal zoom\b", c):
            return W("zoom_reset")
        m = re.match(r"set\s+(?:my\s+)?(?:whatsapp\s+)?about\s+(?:to\s+)?(.+)", c)
        if m:
            return W("set_about", text=m.group(1).strip(), confirm=True)
        if re.search(r"\b(change|set)\b.*\bprofile (photo|picture)\b", c):
            return W("profile_photo")
    if re.search(r"\bwhatsapp\b.*\b(shortcuts?|help)\b", c):
        return W("shortcuts_help")
    if c in ("whatsapp", "check whatsapp", "show whatsapp", "show whatsapp chats", "open whatsapp chats"):
        return {"action": "open_generic", "target": "whatsapp"}
    return None



# ---------------- Brave + YouTube minute commands (elite) ----------------
# Returns {"action":"browser","op":..., ...} or None. Fires only on Brave/
# YouTube/video/tab/browser context or unambiguous browser phrases, so
# Spotify/WhatsApp/media/timer/question routing never hijack. Destructive
# ops (close all tabs, clear data, unsubscribe) carry confirm=True.
def parse_browser(c: str):
    def B(op, **kw):
        d = {"action": "browser", "op": op}; d.update(kw); return d
    brave = bool(re.search(r"\b(brave|browser)\b", c))
    yt = "youtube" in c
    vid = bool(re.search(r"\b(video|videos|shorts|stream|livestream)\b", c))
    tab = bool(re.search(r"\btabs?\b", c))
    if re.search(r"\b(spotify|whatsapp|discord)\b", c) and not (brave or yt):
        return None
    if c in ("open brave", "close brave", "launch brave", "open youtube",
             "open browser", "close browser"):
        return None  # generic open/close app handling owns these
    # "close YouTube" = close that ONE tab, never the whole Brave app.
    # ("tabs" is often misheard as "apps"; trailing filler is common.)
    if re.match(r"close\s+(?:the\s+)?youtube(?:\s+(?:tab|tabs|app|apps))?(?:\s+(?:please|now|that s it|thats it))?$", c):
        return B("close_tab", target="youtube")

    # ---- YouTube search / play by name ----
    m = re.match(r"(?:search|find|look for)\s+(?:for\s+)?(.+?)\s+on\s+youtube$", c)
    if m and m.group(1).strip():
        return B("yt_search", query=m.group(1).strip())
    m = re.match(r"(?:youtube\s+)?search\s+(?:youtube\s+)?(?:for\s+)?(.+)$", c)
    if yt and m and m.group(1).strip() not in ("youtube", ""):
        return B("yt_search", query=m.group(1).strip())
    # "play the first video on YouTube, fullscreen" -> play that result,
    # NOT the player play-toggle K (no player on a results page). Must run
    # before generic play-on-youtube / transport rules. Suffixes in any order.
    m = re.match(r"(?:play|watch|open|click)\s+(?:the\s+)?(first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th)\s+(?:video|result)(?:\s+(?:on\s+youtube|in\s+youtube|on\s+full ?screen|in\s+full ?screen|full ?screen))*$", c)
    if m:
        idx = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3,
               "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5}[m.group(1)]
        return B("yt_play_result", index=idx, fullscreen="full" in c)
    m = re.match(r"play\s+(.+?)\s+on\s+youtube(?:\s+(?:on\s+|in\s+)?full ?screen)?$", c)
    if m and m.group(1).strip() not in ("the first video", "first video"):
        return B("yt_play_query", query=m.group(1).strip(), fullscreen="full" in c)
    m = re.match(r"(?:watch|put on)\s+(.+?)\s+on\s+youtube(?:\s+(?:on\s+|in\s+)?full ?screen)?$", c)
    if m:
        return B("yt_play_query", query=m.group(1).strip(), fullscreen="full" in c)
    m = re.match(r"(?:play|watch|open|click)\s+(?:the\s+)?(first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th)\s+(?:video|result)(?:\s+(?:on\s+|in\s+)?full ?screen)?$", c)
    if m:
        idx = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3,
               "3rd": 3, "fourth": 4, "4th": 4, "fifth": 5, "5th": 5}[m.group(1)]
        return B("yt_play_result", index=idx, fullscreen="full" in c)
    # "play <title> video" / "play mrbeast's video" -> search + play first
    # result. Generic "play the/this/that video" stays player toggle below.
    m = re.match(r"(?:play|watch|put on)\s+(.+?)(?:'s)?\s+video(?:\s+(?:on\s+youtube|in\s+youtube|on\s+full ?screen|in\s+full ?screen|full ?screen))*$", c)
    if m:
        q = re.sub(r"\s+s$", "", m.group(1).strip().strip(","))  # possessive 's
        if q and q not in ("the", "this", "that", "a", "my", "next", "previous", "last"):
            return B("yt_play_query", query=q, fullscreen="full" in c)

    # ---- YouTube pages / navigation ----
    if yt or vid or re.search(r"\b(subscriptions|watch later|liked videos|shorts)\b", c):
        pages = [
            (r"\b(subscriptions|subscribed channels)\b", "yt_subscriptions"),
            (r"\bwatch history\b|\byoutube history\b", "yt_history"),
            (r"\bwatch later\b", "yt_watch_later"),
            (r"\b(liked videos|liked)\b", "yt_liked"),
            (r"\b(trending|explore)\b", "yt_trending"),
            (r"\b(shorts)\b", "yt_shorts"),
            (r"\b(library|your videos|playlists)\b", "yt_library"),
            (r"\b(youtube home|home page|home)\b", "yt_home"),
        ]
        for pat, op in pages:
            if re.search(r"\b(open|show|go to|view|check)\b", c) and re.search(pat, c):
                return B(op)

    # ---- YouTube transport (video/youtube context or unambiguous) ----
    if yt or vid or re.search(r"\b(captions|subtitles|theatre|theater|autoplay|chapters|live chat)\b", c):
        if re.search(r"\b(pause|stop)\b.*\b(video|youtube|shorts|stream)\b", c) or c in ("pause video", "pause youtube"):
            return B("yt_pause")
        if re.search(r"\b(play|resume|unpause|continue)\b.*\b(video|youtube|shorts|stream)\b", c):
            return B("yt_play")
        if (re.search(r"\b(next|skip)\b.*\b(video|short)\b", c) and not re.search(r"\b(forward|ahead|back)\b", c)) or c == "next video":
            return B("yt_next_video")
        if re.search(r"\b(previous|prev|last)\b.*\b(video|short)\b", c):
            return B("yt_previous_video")
        m = re.search(r"\b(?:seek|skip|jump|go|forward)\s*(?:forward|ahead)?\s*(\d+)?\s*(?:seconds|second|sec)?\b", c)
        if re.search(r"\b(seek|skip|jump|go)\b.*\b(forward|ahead)\b", c) or re.match(r"forward\s+\d+", c):
            n = int(m.group(1)) if m and m.group(1) else 10
            return B("yt_seek_forward", seconds=n)
        m = re.search(r"\b(?:seek|skip|jump|go|rewind)\s*(?:back|backward|backwards)?\s*(\d+)?\s*(?:seconds|second|sec)?\b", c)
        if re.search(r"\b(seek|skip|jump|go|rewind)\b.*\b(back|backward|backwards)\b", c) or re.match(r"(rewind|back)\s+\d+", c) or re.search(r"\brewind\b", c):
            n = int(m.group(1)) if m and m.group(1) else 10
            return B("yt_seek_back", seconds=n)
        if re.search(r"\b(restart|replay|start over|from the (start|beginning))\b", c):
            return B("yt_restart")
        if re.search(r"\b(volume up|louder|turn (it|the video) up)\b", c):
            return B("yt_volume_up")
        if re.search(r"\b(volume down|quieter|turn (it|the video) down)\b", c):
            return B("yt_volume_down")
        if re.search(r"\bunmute\b", c):
            return B("yt_unmute")
        if re.search(r"\bmute\b", c) and not tab:
            return B("yt_mute")
        if re.search(r"\b(full ?screen|expand video|maximize video)\b", c):
            return B("yt_fullscreen")
        if re.search(r"\b(theatre|theater) mode\b|\btheatre\b|\btheater\b", c):
            return B("yt_theatre")
        if re.search(r"\b(mini ?player|picture in picture|pop ?out)\b", c):
            return B("yt_miniplayer")
        if re.search(r"\b(captions|subtitles|cc)\b.*\b(off|disable|hide|no)\b", c) or re.search(r"\b(turn off|disable|hide)\b.*\b(captions|subtitles)\b", c):
            return B("yt_captions_off")
        if re.search(r"\b(captions|subtitles|cc)\b", c):
            return B("yt_captions_on")
        if re.search(r"\b(speed up|faster|increase speed|playback speed up)\b", c):
            return B("yt_speed_up")
        if re.search(r"\b(slow down|slower|decrease speed|playback speed down)\b", c):
            return B("yt_speed_down")
        m = re.search(r"\b(?:playback\s+)?speed\s+(?:to\s+)?(0 25|0 5|1|1 25|1 5|1 75|2|half|double|normal)\b", c)
        if m:
            return B("yt_speed_set", speed=m.group(1))
        if re.search(r"\b(quality|resolution|1080p|720p|480p|360p|4k|hd)\b", c):
            return B("yt_quality")
        if re.search(r"\b(loop|repeat this video|repeat video)\b", c):
            return B("yt_loop")
        if re.search(r"\bautoplay\b", c):
            return B("yt_autoplay")
        if re.search(r"\b(chapters|chapter list)\b", c):
            return B("yt_chapters")
        if re.search(r"\b(live chat|open chat|show chat)\b", c):
            return B("yt_live_chat")

    # ---- YouTube social / save (confirm unsubscribe) ----
    if yt or vid or "channel" in c or re.search(r"\b(bell|comments|watch later)\b", c):
        if re.search(r"\bunsubscribe\b", c):
            return B("yt_unsubscribe", confirm=True)
        if re.search(r"\bsubscribe\b", c):
            return B("yt_subscribe")
        if re.search(r"\b(bell|notifications? bell|ring the bell|all notifications)\b", c):
            return B("yt_bell")
        if re.search(r"\bdislike\b", c):
            return B("yt_dislike")
        if re.search(r"\b(like|thumbs up)\b.*\b(video|short|this|it)\b", c) or c in ("like video", "like this video"):
            return B("yt_like")
        if re.search(r"\b(scroll|show|open|read)\b.*\bcomments?\b", c) or c == "comments":
            return B("yt_comments")
        if re.search(r"\b(share|copy link|copy video link|share this video)\b", c):
            return B("yt_share")
        if re.search(r"\b(save|add)\b.*\bwatch later\b", c):
            return B("yt_save_watch_later")
        m = re.match(r"(?:save|add)\s+(?:this|it|the video|this video)\s+to\s+(?:my\s+)?(?:playlist\s+)?(.+?)(?:\s+playlist)?$", c)
        if m and "watch later" not in c:
            return B("yt_save_playlist", name=m.group(1).strip())
        if re.search(r"\b(save|add)\b.*\b(playlist|library)\b", c):
            return B("yt_save_playlist", name="")
        if re.search(r"\b(next|scroll|swipe)\b.*\bshort\b", c):
            return B("yt_next_video")

    # ---- Brave tabs / windows ----
    individual = bool(re.search(r"\b(individually|one by one|single|each)\b", c))
    if not individual and (re.search(r"\b(close|quit)\b.*\ball\b.*\btabs?\b", c) or c == "close all tabs"):
        return B("close_all_tabs", confirm=True)
    if re.search(r"\bclose\b.*\btabs?\b", c) or c == "close tab":
        # One tab only, even when phrased plural ("close tabs one by one",
        # "close YouTube tabs individually"). Repeat the command per tab.
        return B("close_tab", target="youtube" if yt else "")
    if re.search(r"\b(new|open a|open)\b.*\bprivate\b.*\b(window|tab)?\b", c) or re.search(r"\b(private window|incognito|private tab|private browsing)\b", c):
        return B("new_private_window")
    if re.search(r"\b(new|open a|open another)\b.*\bwindow\b", c) or c == "new window":
        return B("new_window")
    if re.search(r"\b(new|open a|open another|another)\b.*\btab\b", c) or c in ("new tab", "open tab"):
        return B("new_tab")
    if re.search(r"\b(reopen|restore|bring back)\b.*\b(closed\s+)?tab\b", c):
        return B("reopen_tab")
    if re.search(r"\b(next|right)\s+tab\b|\btab\s+(next|right)\b|\bswitch tab\b", c):
        return B("next_tab")
    if re.search(r"\b(previous|prev|left)\s+tab\b|\btab\s+(previous|left)\b", c):
        return B("previous_tab")
    if c in ("last tab", "go to last tab"):
        return B("tab_number", number=9)
    m = re.search(r"\b(?:go to|open|switch to)?\s*tab\s+(1|2|3|4|5|6|7|8|9|one|two|three|four|five|six|seven|eight|nine|last)\b", c)
    if m:
        words = {"one":1,"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,"eight":8,"nine":9,"last":9}
        n = words.get(m.group(1), None) or int(m.group(1))
        return B("tab_number", number=n)
    if re.search(r"\bunpin\b.*\btab\b", c):
        return B("unpin_tab")
    if re.search(r"\bpin\b.*\btab\b", c):
        return B("pin_tab")
    if re.search(r"\bunmute\b.*\btab\b", c):
        return B("unmute_tab")
    if re.search(r"\bmute\b.*\btab\b", c):
        return B("mute_tab")
    if re.search(r"\bduplicate\b.*\btab\b", c):
        return B("duplicate_tab")
    if re.search(r"\b(tab group|group (this|the) tab|group tabs)\b", c):
        return B("tab_group")
    if re.search(r"\bsplit (view|screen)\b|\bsplit\b.*\btabs?\b", c):
        return B("split_view")

    if re.search(r"\b(clear|delete)\b.*\b(browsing data|browser data|cache|cookies)\b", c):
        return B("clear_data", confirm=True)
    # ---- Brave navigation / page ----
    if brave or tab or re.search(r"\b(address bar|bookmark|bookmarks|history|downloads|extensions|find in page|reading list|devtools|developer tools|sidebar|side panel|translate|screenshot|inspect element)\b", c):
        if re.search(r"\b(address bar|url bar|omnibox|go to address|type address)\b", c):
            return B("address_bar")
        m = re.match(r"(?:go to|open|visit)\s+(.+?)(?:\s+in\s+brave)?$", c)
        if brave and m and re.search(r"\b(com|in|org|net|io|ai|co)\b", m.group(1)):
            return B("open_url", query=m.group(1).strip())
        if re.search(r"\b(bookmark this|add bookmark|bookmark page|save this page to bookmarks)\b", c):
            return B("add_bookmark")
        if re.search(r"\b(bookmark manager|manage bookmarks|all bookmarks)\b", c):
            return B("bookmark_manager")
        if re.search(r"\b(open|show|view|check)\b.*\bbookmarks?\b", c) or c == "bookmarks":
            return B("bookmarks")
        if re.search(r"\b(clear|delete)\b.*\b(browsing data|history|cache|cookies|data)\b", c):
            return B("clear_data", confirm=True)
        if re.search(r"\b(open|show|view|check)\b.*\bhistory\b", c) or c in ("history", "brave history", "browser history"):
            return B("history")
        if re.search(r"\b(open|show|view|check)\b.*\bdownloads?\b", c) or c in ("downloads", "brave downloads"):
            return B("downloads")
        if re.search(r"\b(open|show|manage)\b.*\bextensions?\b", c) or c in ("extensions", "brave extensions"):
            return B("extensions")
        if re.search(r"\b(brave|browser)\b.*\b(settings|preferences)\b", c) or re.search(r"\b(open|show)\b.*\b(brave|browser) settings\b", c):
            return B("brave_settings")
        if re.search(r"\b(profile|manage profile|switch profile)\b", c) and brave:
            return B("profile")
        if re.search(r"\b(sidebar|side panel)\b", c):
            return B("sidebar")
        if re.search(r"\breading list\b", c):
            return B("reading_list")
        if re.search(r"\btranslate\b.*\b(page|this|site)?\b", c):
            return B("translate")
        if re.search(r"\b(screenshot|screen shot|capture page)\b", c):
            return B("screenshot")
        if re.search(r"\b(devtools|developer tools|inspect element|inspect page|console)\b", c):
            return B("devtools")
    if re.search(r"\b(find in page|find on page|search in page|search this page)\b", c):
        m = re.search(r"\bfind\s+(.+?)\s+in\s+(?:this\s+)?page$", c)
        return B("find_in_page", query=m.group(1).strip() if m else "")
    m = re.match(r"find\s+(.+?)\s+in\s+(?:this\s+)?page$", c)
    if m:
        return B("find_in_page", query=m.group(1).strip())
    if re.search(r"\bprint\b.*\b(page|this|brave|browser)?\b", c) and (brave or "page" in c):
        return B("print_page")
    if re.search(r"\bsave\b.*\b(page|webpage|this page)\b", c):
        return B("save_page")
    if re.search(r"\b(hard reload|hard refresh|force reload)\b", c):
        return B("hard_reload")
    if re.search(r"\b(reload|refresh)\b.*\b(page|tab|brave|browser|youtube|video)?\b", c) and (brave or yt or "page" in c or "tab" in c or c in ("reload", "refresh", "reload page", "refresh page")):
        return B("reload")
    if re.search(r"\b(go back|back)\b.*\b(brave|browser|page|youtube)?\b", c) and (brave or yt or c in ("go back", "browser back", "brave back")):
        return B("back")
    if re.search(r"\b(go forward|forward)\b.*\b(brave|browser|page)?\b", c) and (brave or c in ("go forward", "browser forward")):
        return B("forward")
    if re.search(r"\b(home page|go home|browser home|brave home)\b", c) and not yt:
        return B("home")
    if re.search(r"\b(full ?screen)\b", c) and brave:
        return B("fullscreen")
    if re.search(r"\bzoom\s+in\b|\bbigger\b.*\b(page|brave|browser)\b", c) and (brave or "page" in c or c == "zoom in"):
        return B("zoom_in")
    if re.search(r"\bzoom\s+out\b|\bsmaller\b.*\b(page|brave|browser)\b", c) and (brave or "page" in c or c == "zoom out"):
        return B("zoom_out")
    if re.search(r"\b(zoom reset|reset zoom|normal zoom|zoom 100)\b", c):
        return B("zoom_reset")
    if brave and re.search(r"\bsearch\b", c):
        q = re.sub(r".*?\bsearch\b\s*(?:for\s+)?", "", c)
        q = re.sub(r"\s+in\s+brave$", "", q).strip()
        if q and q != "brave":
            return B("brave_search", query=q)
    return None



def parse_command(cmd: str) -> dict:
    """Map a command string to an action dict. Unknown -> {'action': 'handoff'}."""
    c = fix_words(normalise(cmd))
    if not c:
        return {"action": "none"}
    # Meta: talking ABOUT Coco sending things -> answer locally, never forward.
    if re.search(r"\b(why|what for)\b.*\b(send|sending|sent)\b.*\barthur\b", c) \
            or re.search(r"\b(do not|dont|never|stop)\b.*\bsend\b.*\b(arthur|other)\b", c):
        return {"action": "chat", "topic": "meta_send"}
    # Negated fragments ("do not let him sleep") must never trigger the action.
    if re.search(r"\b(do not|dont|never)\b.*\b(sleep|lock|open|close|send)\b", c):
        return {"action": "none"}
    # Connectivity status: answered locally, online or offline.
    if re.search(r"\b(are you|are we|is coco|is the internet|internet|connection)\b.*\b(online|offline|connected|working)\b", c) \
            or re.search(r"\b(online or offline|offline or online|check (the )?(internet|connection)|internet status|connection status)\b", c):
        return {"action": "connectivity_status"}
    # Presence: minute check-ins answered locally, never handoff.
    if re.search(r"\b(can you hear me|you there|are you there|are you awake|are you listening|do you hear me|hello coco)\b", c) or c in ("you there", "hear me"):
        return {"action": "chat", "topic": "presence"}
    # Sign-in / account help: escalate to Arthur explicitly, never ignore.
    if re.search(r"\b(sign in|log in|login|sign up|password|otp|verification code)\b", c):
        return {"action": "handoff", "text": c}
    # WhatsApp minute commands before Spotify: 'open whatsapp settings' etc.
    _wa = parse_whatsapp(c)
    if _wa:
        return _wa
    # Brave/YouTube before Spotify: 'pause video', 'brave settings' must not hijack.
    _browser = parse_browser(c)
    if _browser:
        return _browser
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
    # General question -> Arthur answers (Coco is mini-Arthur, Arthur is the brain).
    # Real questions only: lone "what"/fragments are ignored, never forwarded.
    words = c.split()
    # Fragment guard (2026-12-18): "how about it" was forwarded to Arthur.
    # Real question needs a topic: >=4 meaningful words (explain/define/
    # tell-me-about need >=3 topic words after the opener).
    if re.match(r"(how|what) about (it|that|this|them|him|her)$", c):
        return {"action": "none"}
    is_question = (
        (re.match(r"(what|who|when|where|why|how)\b", c) and len(words) >= 5
         and len(meaningful_words(c)) >= 4)
        or (re.match(r"(explain|define)\b", c) and len(words) >= 4
            and len(meaningful_words(c)) >= 3)
        or (re.match(r"tell me about\b", c) and len(words) >= 6
            and len(meaningful_words(c)) >= 4))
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
        if re.search(r"\ball\b", c) and not re.search(r"\b(individually|one by one)\b", c):
            return {"action": "browser", "op": "close_all_tabs", "confirm": True}
        return {"action": "browser", "op": "close_tab",
                "target": "youtube" if "youtube" in c else ""}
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
# WhatsApp ops that are pure local UI (work offline); all other WhatsApp ops
# need internet (messaging, calls, status, chat management sync, settings sync).
LOCAL_WHATSAPP_OPS = {"zoom_in", "zoom_out", "zoom_reset", "shortcuts_help",
                      "close_chat", "chat_next", "chat_previous", "scroll_up", "scroll_down"}
# Browser ops that are pure local UI; YouTube/pages/search need internet.
LOCAL_BROWSER_OPS = {"new_tab", "new_window", "new_private_window", "close_tab",
                     "close_all_tabs", "reopen_tab", "next_tab", "previous_tab",
                     "tab_number", "pin_tab", "unpin_tab", "mute_tab", "unmute_tab",
                     "duplicate_tab", "tab_group", "split_view", "address_bar",
                     "add_bookmark", "bookmark_manager", "bookmarks", "history",
                     "downloads", "extensions", "brave_settings", "clear_data",
                     "profile", "sidebar", "reading_list", "devtools", "find_in_page",
                     "print_page", "save_page", "reload", "hard_reload", "back",
                     "forward", "home", "fullscreen", "zoom_in", "zoom_out",
                     "zoom_reset", "screenshot", "yt_pause", "yt_play",
                     "yt_seek_forward", "yt_seek_back", "yt_restart",
                     "yt_volume_up", "yt_volume_down", "yt_mute", "yt_unmute",
                     "yt_fullscreen", "yt_theatre", "yt_miniplayer",
                     "yt_captions_on", "yt_captions_off", "yt_speed_up",
                     "yt_speed_down", "yt_speed_set", "yt_loop", "yt_autoplay"}

# open_generic targets that are actually websites in Brave (mirror of SITES
# in coco.py); opening these needs internet, opening local apps does not.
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
    if kind == "whatsapp":
        return action.get("op") not in LOCAL_WHATSAPP_OPS
    if kind == "browser":
        return action.get("op") not in LOCAL_BROWSER_OPS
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
    if kind == "whatsapp":
        return "We're offline, partner. WhatsApp needs internet for that. Local apps and files still work."
    if kind == "browser":
        return "We're offline, partner. YouTube needs internet for that. Tabs and local pages still work."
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
