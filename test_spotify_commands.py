"""Spotify minute-command parse suite: 96 cases."""
import sys; import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from commands import parse_command
cases=[
("play spotify","play"),("pause spotify","pause"),("resume music","resume"),("next song","next"),
("previous song","previous"),("replay this song","replay"),("restart the song","replay"),
("shuffle on","shuffle_on"),("shuffle off","shuffle_off"),("toggle shuffle","shuffle_toggle"),
("repeat this song","repeat_one"),("repeat all","repeat_all"),("repeat off","repeat_off"),("toggle repeat","repeat_toggle"),
("like this song","like"),("unlike this song","unlike"),("add this to my library","like"),
("add this to playlist gym","add_to_playlist"),("add this to a playlist","add_to_playlist"),
("add blinding lights to the queue","add_to_queue"),("add this to queue","queue_current"),
("open queue","open_queue"),("clear the queue","clear_queue"),("play next","play_next"),
("search for arjit singh on spotify","search"),("search artist eminem on spotify","search"),
("search album after hours on spotify","search"),("search playlist lofi beats on spotify","search"),
("play song blinding lights","play_query"),("play artist eminem","play_query"),
("play album after hours","play_query"),("play playlist gym hits","play_query"),
("play blinding lights by the weeknd","play_query"),("play daily mix 2","play_query"),
("play discover weekly","play_query"),("play release radar","play_query"),
("spotify volume to 50 percent","volume_set"),("mute spotify","mute"),("unmute spotify","unmute"),
("spotify volume up","volume_up"),("spotify volume down","volume_down"),
("seek forward 10 seconds","seek_forward"),("seek back 10 seconds","seek_back"),
("go to the artist","go_artist"),("go to the album","go_album"),("show lyrics","lyrics"),
("open devices","devices"),("fullscreen spotify","fullscreen"),("open miniplayer","miniplayer"),
("open liked songs","liked"),("open recently played","recent"),("open charts","charts"),
("open now playing","now_playing"),("play podcast huberman lab","play_query"),
("podcast speed to 1 5","podcast_speed"),("speed up podcast","podcast_speed"),
("open audiobooks","audiobooks"),("create playlist called focus","create_playlist"),
("follow this artist","follow_artist"),("share this song","share"),("download this playlist","download"),
("open spotify settings","settings"),("spotify home","home"),("open your library","library"),
("open search bar","search_nav"),("spotify back","back"),("spotify forward","forward"),
("play something good on spotify","play_something"),("open podcasts","podcasts"),
]
cases += [
("who sings this","now_playing"),("what song is this","now_playing"),("more like this","radio_song"),
("artist radio","radio_artist"),("smart shuffle","smart_shuffle"),("enhance playlist","smart_shuffle"),
("play ai dj","play_query"),("create ai playlist","ai_playlist"),("play my blend","blend"),
("sleep timer 30 minutes","sleep_timer"),("open equalizer","equalizer"),("private session","private_session"),
("explicit filter","explicit_filter"),("crossfade settings","crossfade"),("gapless playback","gapless"),
("download quality","download_quality"),("audio quality","audio_quality"),("normalize volume","normalize"),
("put on some lofi beats","play_query"),("queue up starboy","add_to_queue"),
("save this to my playlist","add_to_playlist"),("skip this","next"),("turn it up a bit","volume_up"),
("turn it down","volume_down"),("add this to cue","queue_current"),("open play list gym","open_generic"),
("search spotfy for eminem","search"),
]
fails=[]
for cmd,exp in cases:
    a=parse_command(cmd); op=a.get("op") or a.get("action")
    if op!=exp: fails.append((cmd,exp,a))
print(f"{len(cases)-len(fails)}/{len(cases)} pass")
for f in fails: print("FAIL",f)
# guards: must NOT be spotify
for cmd in ["pause","close all tabs in brave","message tharsith saying hi","open spotify","close spotify","volume up","what is resonance in electrical circuits"]:
    print(cmd,"->",parse_command(cmd))
