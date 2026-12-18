"""Brave + YouTube parse suite. Parse only: no browser opened by tests."""
from commands import parse_command, requires_internet

CASES = [
    # Brave tabs/windows
    ("new tab", "browser", "new_tab"), ("open a new tab", "browser", "new_tab"),
    ("another tab", "browser", "new_tab"), ("new window", "browser", "new_window"),
    ("open another window", "browser", "new_window"),
    ("private window", "browser", "new_private_window"),
    ("open private window", "browser", "new_private_window"),
    ("incognito window", "browser", "new_private_window"),
    ("close tab", "browser", "close_tab"), ("close this tab", "browser", "close_tab"),
    ("close current tab", "browser", "close_tab"),
    ("close all tabs", "browser", "close_all_tabs"),
    ("close youtube tab", "browser", "close_tab"),
    ("close the youtube tab", "browser", "close_tab"),
    ("close youtube", "browser", "close_tab"),
    ("close youtube apps", "browser", "close_tab"),
    ("close youtube that s it", "browser", "close_tab"),
    ("close tabs one by one", "browser", "close_tab"),
    ("close tabs individually", "browser", "close_tab"),
    ("close individual tabs", "browser", "close_tab"),
    ("close youtube tabs individually", "browser", "close_tab"),
    ("reopen closed tab", "browser", "reopen_tab"),
    ("restore tab", "browser", "reopen_tab"),
    ("next tab", "browser", "next_tab"), ("previous tab", "browser", "previous_tab"),
    ("tab 1", "browser", "tab_number"), ("go to tab 3", "browser", "tab_number"),
    ("tab nine", "browser", "tab_number"), ("last tab", "browser", "tab_number"),
    ("pin this tab", "browser", "pin_tab"), ("unpin tab", "browser", "unpin_tab"),
    ("mute tab", "browser", "mute_tab"), ("mute this tab", "browser", "mute_tab"),
    ("unmute tab", "browser", "unmute_tab"),
    ("duplicate tab", "browser", "duplicate_tab"),
    ("group this tab", "browser", "tab_group"),
    ("split view", "browser", "split_view"),
    # Brave navigation/pages
    ("address bar", "browser", "address_bar"),
    ("bookmark this page", "browser", "add_bookmark"),
    ("add bookmark", "browser", "add_bookmark"),
    ("open bookmarks", "browser", "bookmarks"),
    ("bookmark manager", "browser", "bookmark_manager"),
    ("open history", "browser", "history"), ("brave history", "browser", "history"),
    ("open downloads", "browser", "downloads"),
    ("open extensions", "browser", "extensions"),
    ("open brave settings", "browser", "brave_settings"),
    ("browser settings", "browser", "brave_settings"),
    ("clear browsing data", "browser", "clear_data"),
    ("clear cache", "browser", "clear_data"),
    ("open brave profile", "browser", "profile"),
    ("toggle sidebar", "browser", "sidebar"),
    ("open reading list", "browser", "reading_list"),
    ("translate this page", "browser", "translate"),
    ("take a screenshot", "browser", "screenshot"),
    ("open devtools", "browser", "devtools"),
    ("inspect element", "browser", "devtools"),
    ("find in page", "browser", "find_in_page"),
    ("find pricing in this page", "browser", "find_in_page"),
    ("print this page", "browser", "print_page"),
    ("save this page", "browser", "save_page"),
    ("reload page", "browser", "reload"), ("refresh page", "browser", "reload"),
    ("hard reload", "browser", "hard_reload"),
    ("go back", "browser", "back"), ("browser forward", "browser", "forward"),
    ("brave home page", "browser", "home"),
    ("fullscreen brave", "browser", "fullscreen"),
    ("zoom in", "browser", "zoom_in"), ("zoom out", "browser", "zoom_out"),
    ("reset zoom", "browser", "zoom_reset"),
    ("search cricket scores in brave", "browser", "brave_search"),
    # YouTube search/play/pages
    ("search lofi beats on youtube", "browser", "yt_search"),
    ("search lofi on youtube", "browser", "yt_search"),
    ("youtube search for genshin trailer", "browser", "yt_search"),
    ("play starboy on youtube", "browser", "yt_play_query"),
    ("watch coding tutorial on youtube", "browser", "yt_play_query"),
    ("play the first video", "browser", "yt_play_result"),
    ("play the first video on fullscreen", "browser", "yt_play_result"),
    ("play the first video on youtube fullscreen", "browser", "yt_play_result"),
    ("play mrbeast on youtube fullscreen", "browser", "yt_play_query"),
    ("play second video", "browser", "yt_play_result"),
    ("play mrbeast's video", "browser", "yt_play_query"),
    ("play i recreated video games in real life video", "browser", "yt_play_query"),
    ("play the video", "browser", "yt_play"),
    ("open youtube home", "browser", "yt_home"),
    ("open trending on youtube", "browser", "yt_trending"),
    ("open subscriptions", "browser", "yt_subscriptions"),
    ("open youtube history", "browser", "yt_history"),
    ("open watch later", "browser", "yt_watch_later"),
    ("open liked videos", "browser", "yt_liked"),
    ("open shorts", "browser", "yt_shorts"),
    ("open youtube library", "browser", "yt_library"),
    # YouTube transport
    ("pause video", "browser", "yt_pause"), ("pause youtube", "browser", "yt_pause"),
    ("play video", "browser", "yt_play"), ("resume video", "browser", "yt_play"),
    ("next video", "browser", "yt_next_video"),
    ("previous video", "browser", "yt_previous_video"),
    ("seek forward 30 seconds in video", "browser", "yt_seek_forward"),
    ("skip forward in video", "browser", "yt_seek_forward"),
    ("seek back 10 seconds in video", "browser", "yt_seek_back"),
    ("rewind video", "browser", "yt_seek_back"),
    ("restart video", "browser", "yt_restart"),
    ("turn the video up", "browser", "yt_volume_up"),
    ("video volume down", "browser", "yt_volume_down"),
    ("mute video", "browser", "yt_mute"), ("unmute video", "browser", "yt_unmute"),
    ("fullscreen video", "browser", "yt_fullscreen"),
    ("theatre mode", "browser", "yt_theatre"),
    ("miniplayer video", "browser", "yt_miniplayer"),
    ("captions on", "browser", "yt_captions_on"),
    ("turn off captions", "browser", "yt_captions_off"),
    ("speed up video", "browser", "yt_speed_up"),
    ("slow down video", "browser", "yt_speed_down"),
    ("video speed to 2", "browser", "yt_speed_set"),
    ("video quality 1080p", "browser", "yt_quality"),
    ("loop this video", "browser", "yt_loop"),
    ("toggle autoplay", "browser", "yt_autoplay"),
    ("show chapters", "browser", "yt_chapters"),
    ("open live chat", "browser", "yt_live_chat"),
    # YouTube social/save
    ("like this video", "browser", "yt_like"),
    ("dislike this video", "browser", "yt_dislike"),
    ("subscribe to this channel", "browser", "yt_subscribe"),
    ("unsubscribe from this channel", "browser", "yt_unsubscribe"),
    ("ring the bell", "browser", "yt_bell"),
    ("show comments", "browser", "yt_comments"),
    ("share this video", "browser", "yt_share"),
    ("copy video link", "browser", "yt_share"),
    ("save to watch later", "browser", "yt_save_watch_later"),
    ("save this video to my study playlist", "browser", "yt_save_playlist"),
    # mishearings
    ("open bravee settings", "browser", "brave_settings"),
    ("search lofi on you tube", "browser", "yt_search"),
    ("book mark this page", "browser", "add_bookmark"),
    ("capshuns on", "browser", "yt_captions_on"),
    ("open down loads", "browser", "downloads"),
]

GUARDS = [
    ("pause spotify", "spotify"), ("shuffle on", "spotify"),
    ("like this song", "spotify"), ("next song", "spotify"),
    ("open queue", "spotify"), ("fullscreen", "spotify"),
    ("archive chat with tharsith", "whatsapp"),
    ("message gay on whatsapp saying hi", "whatsapp"),
    ("open whatsapp settings", "whatsapp"),
    ("open brave", "open_app"), ("close brave", "close_app"),
    ("open youtube", "open_generic"), ("open instagram in brave", "open_generic"),
    ("pause", "pause"), ("stop listening", "pause"),
    ("volume up", "volume"), ("what is the time", "time"),
    ("set a timer for 5 minutes", "timer"),
    ("message arthur that hi", "dictate"),
    ("search fee exam questions", "web_search"),
]

def main():
    fails = 0
    for cmd, action, op in CASES:
        got = parse_command(cmd)
        ok = got.get("action") == action and got.get("op") == op
        if not ok:
            fails += 1
            print(f"FAIL {cmd!r} -> {got} (expected {action}/{op})")
    print(f"Brave/YouTube: {len(CASES)-fails}/{len(CASES)} pass")
    gfails = 0
    for cmd, action in GUARDS:
        got = parse_command(cmd)
        if got.get("action") != action:
            gfails += 1
            print(f"GUARD FAIL {cmd!r} -> {got} (expected {action})")
    print(f"Guards: {len(GUARDS)-gfails}/{len(GUARDS)} pass")
    # confirm flags + query/number extraction + offline gating
    assert parse_command("close all tabs").get("confirm") is True
    assert parse_command("close youtube").get("target") == "youtube"
    assert parse_command("close tabs one by one").get("op") == "close_tab"
    assert parse_command("clear browsing data").get("confirm") is True
    assert parse_command("unsubscribe from this channel").get("confirm") is True
    assert parse_command("tab 3").get("number") == 3
    assert parse_command("seek forward 30 seconds in video").get("seconds") == 30
    assert parse_command("search lofi beats on youtube").get("query") == "lofi beats"
    assert requires_internet(parse_command("search lofi on youtube")) is True
    assert requires_internet(parse_command("new tab")) is False
    assert requires_internet(parse_command("pause video")) is False
    print("Confirm/extraction/offline asserts: OK")
    raise SystemExit(1 if fails or gfails else 0)

if __name__ == "__main__":
    main()
