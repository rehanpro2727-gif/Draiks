"""WhatsApp minute-command parse suite: 90+ cases. Parse only: no messages
sent, no chats opened, WhatsApp app never launched by this suite."""
import sys; import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from commands import parse_command, requires_internet
cases = [
# messaging / reply
("message tharsith on whatsapp saying hi bro","message"),
("message gay saying exam over","message"),
("text rithu saying good night","message"),
("message ritu on whatsapp saying sorry","message"),
("send hello to tharsith on whatsapp","message"),
("message tharsith on watsapp saying hi","message"),
("message tharsith on whatsap saying hi","message"),
("reply to tharsith saying on my way","reply"),
("reply to rithuu on whatsapp saying okay","reply"),
("reply saying thanks bro","reply_current"),
("reply to the last message saying done","reply_current"),
# calls / voice note
("call tharsith on whatsapp","voice_call"),
("voice call rithuu","voice_call"),
("video call tharsith on whatsapp","video_call"),
("video call gay","video_call"),
("end the call on whatsapp","end_call"),
("send a voice note to tharsith","voice_note"),
("record voice message to rithuu on whatsapp","voice_note"),
# search
("search chats for exam","search_chats"),
("search messages for notes","search_chats"),
("search for tharsith on whatsapp","search_chats"),
("search whatsapp for timetable","search_chats"),
("search in chat with tharsith for notes","search_in_chat"),
("search exam in this chat","search_in_chat"),
("jump to date 12 december in whatsapp chat","jump_to_date"),
# create
("new chat on whatsapp","new_chat"),
("start a new chat","new_chat"),
("create a whatsapp group called cse q","new_group"),
("make a new group on whatsapp","new_group"),
("create broadcast list called family","new_broadcast"),
("create a community on whatsapp","new_community"),
("create a channel called coco updates on whatsapp","new_channel"),
("follow the coco channel on whatsapp","follow_channel"),
("open channels on whatsapp","channels"),
("open communities on whatsapp","communities"),
# status
("open status on whatsapp","status"),
("check rithuu status","view_status"),
("post status saying exam done","post_status"),
("add a whatsapp status","post_status"),
# chat management
("archive chat with tharsith","archive_chat"),
("archive this chat","archive_chat"),
("unarchive chat with gay","unarchive_chat"),
("mute chat with rithuu for 8 hours","mute_chat"),
("mute this chat","mute_chat"),
("unmute chat with tharsith","unmute_chat"),
("pin chat with tharsith","pin_chat"),
("pin this chat","pin_chat"),
("unpin chat with gay","unpin_chat"),
("mark chat with tharsith as unread","mark_unread"),
("mark this chat as unread","mark_unread"),
("mark chat with rithuu as read","mark_read"),
("lock chat with tharsith","lock_chat"),
("unlock chat with tharsith","unlock_chat"),
("open archived chats","archived_chats"),
("open locked chats","locked_chats"),
("open starred messages","starred_messages"),
("star this message","star_message"),
("unstar the last message","unstar_message"),
# destructive (confirm)
("delete chat with tharsith","delete_chat"),
("delete this chat","delete_chat"),
("clear chat with gay","clear_chat"),
("clear this chat","clear_chat"),
("exit the cse q group","exit_group"),
("leave this group","exit_group"),
("block tharsith on whatsapp","block_contact"),
("report gay on whatsapp","report_contact"),
("unblock tharsith on whatsapp","unblock_contact"),
("delete the last message","delete_message"),
("delete for everyone","delete_message"),
("edit the last message to sorry bro","edit_message"),
# message actions
("react to this message with heart","react"),
("react with laugh","react"),
("forward this message to tharsith","forward_message"),
("forward the last message","forward_message"),
("copy the last message","copy_message"),
("download the photo from tharsith on whatsapp","download_media"),
("download media on whatsapp","download_media"),
# attach
("send a photo to tharsith on whatsapp","attach"),
("attach document on whatsapp","attach"),
("share my location to rithuu on whatsapp","attach"),
("send a poll to gay on whatsapp","attach"),
("send sticker on whatsapp","attach"),
("open emoji on whatsapp","attach"),
("open gif on whatsapp","attach"),
("attach contact to tharsith on whatsapp","attach"),
("send camera photo on whatsapp","attach"),
# disappearing / filters / navigation
("turn on disappearing messages for 24 hours","disappearing_messages"),
("disappearing messages off in this chat","disappearing_messages"),
("show unread chats on whatsapp","filter_unread"),
("filter groups on whatsapp","filter_groups"),
("show groups on whatsapp","filter_groups"),
("next chat","chat_next"),
("previous chat","chat_previous"),
("close this chat","close_chat"),
("scroll up in whatsapp chat","scroll_up"),
("scroll down in this chat","scroll_down"),
# settings family
("open whatsapp settings","settings"),
("whatsapp privacy settings","privacy_settings"),
("open whatsapp notifications","notification_settings"),
("change whatsapp wallpaper","wallpaper_settings"),
("whatsapp chat backup","chat_backup"),
("open whatsapp storage","storage_settings"),
("whatsapp dark mode","dark_mode"),
("open my whatsapp profile","profile"),
("open whatsapp linked devices","linked_devices"),
("whatsapp keyboard shortcuts help","shortcuts_help"),
("zoom in whatsapp","zoom_in"),
("zoom out whatsapp","zoom_out"),
("reset zoom whatsapp","zoom_reset"),
("set my whatsapp about to busy","set_about"),
("change whatsapp profile photo","profile_photo"),
]
fails=[]
for cmd,exp in cases:
    a=parse_command(cmd); op=a.get("op") or a.get("action")
    if a.get("action")!="whatsapp" or op!=exp: fails.append((cmd,exp,a))
print(f"{len(cases)-len(fails)}/{len(cases)} pass")
for f in fails: print("FAIL",f)
# confirm guards: destructive/call/post must require confirmation
for cmd in ["delete chat with tharsith","clear this chat","block gay on whatsapp",
            "call tharsith on whatsapp","video call rithuu","post status saying hi",
            "forward this message to gay","send a photo to tharsith on whatsapp",
            "exit the cse q group","delete the last message"]:
    a=parse_command(cmd)
    print("CONFIRM",cmd,"->",a.get("op"),"confirm=",a.get("confirm"))
    assert a.get("confirm") is True, cmd
# contact fixes + author guard
assert parse_command("message gay saying hi")["name"]=="Tharsith"
assert parse_command("message ritu saying hi")["name"]=="Rithuu"
assert parse_command("message author on whatsapp saying hi")["action"]=="dictate"
assert parse_command("message arthur saying hi")["action"]=="dictate"
# offline gating
assert requires_internet(parse_command("message tharsith on whatsapp saying hi")) is True
assert requires_internet(parse_command("archive chat with tharsith")) is True
assert requires_internet(parse_command("zoom in whatsapp")) is False
assert requires_internet(parse_command("close this chat")) is False
# guards: must NOT be whatsapp
guards=[("pause","pause"),("pause spotify","spotify"),("play daily mix 2","spotify"),
("like this song","spotify"),("open queue","spotify"),("close all tabs in brave","browser"),
("open whatsapp","open_generic"),("close whatsapp","close_generic"),
("message tharsith on discord saying hi","send_message"),
("volume up","volume"),("mute","volume"),("what is resonance in electrical circuits","dictate"),
("search google for emf notes","web_search"),("set timer 5 minutes","timer"),
("open spotify settings","spotify"),("close brave","close_app"),
("what is the time","time"),("how are you","chat"),("open instagram in brave","open_generic")]
gfails=[]
for cmd,exp in guards:
    a=parse_command(cmd)
    if a.get("action")!=exp: gfails.append((cmd,exp,a))
print(f"guards {len(guards)-len(gfails)}/{len(guards)} pass")
for f in gfails: print("GUARD FAIL",f)
assert not fails and not gfails
print("ALL WHATSAPP PARSE TESTS PASS (no messages sent, no chats opened)")
