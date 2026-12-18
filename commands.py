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
