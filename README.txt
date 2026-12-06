WINDUP-BOARD  -  Powered by RhavaApps
=====================================
Tap sounds on your phone, they play on your PC into Discord, games, chat
and your headset at the same time.


ONE-TIME SETUP (about 5 minutes)
--------------------------------
1) Install Python (free)
   https://www.python.org/downloads/
   On the first screen TICK "Add python.exe to PATH", then Install.

2) Install VB-Cable (free virtual audio cable)
   https://vb-audio.com/Cable/
   Unzip it, right-click VBCABLE_Setup_x64.exe > Run as administrator > Install.
   Restart your PC.

3) Double-click "Start WindUP-Board.bat"
   If Windows Firewall asks, tick "Private networks" and click Allow
   (this lets your phone reach the PC). Keep the black window open.

4) The Engine page opens in your browser. Use Chrome or Edge.
   - Click "Start engine" and allow the microphone.
   - Send sounds to:      CABLE Input (VB-Audio Virtual Cable)
   - Mix my microphone:   ON, and pick your REAL mic (headset etc.)
   - Let me hear sounds:  ON, and pick your headset/speakers
   - Press "Test beep" to check.

5) Point everything at the cable. This is what makes it work for
   everything:
   - Easiest: Windows Settings > System > Sound > Input >
     set "CABLE Output" as the default microphone.
     Most games and apps then use it automatically.
   - Discord: User Settings > Voice & Video > Input Device: CABLE Output.
       * Noise Suppression: None (Krisp can filter out sound effects)
       * Echo Cancellation: Off
       * Input Sensitivity: turn "Automatically determine" off and drag
         it low, or the start of sounds can get cut off.
   - In-game voice chat (CoD, Fortnite, etc): set microphone to
     CABLE Output if it doesn't use the Windows default.

6) On your phone (same Wi-Fi), open the address shown on the Engine page,
   e.g. http://192.168.1.20:8765
   Then "Add to Home Screen" so it opens like an app.


WHAT'S INSIDE
-------------
342 original sound effects, made specially for this app, in 10 categories:
Hype, Comedy, Game, Impacts, Alerts, Drums, Music, Stings, Sci-Fi and
Ambience. They're yours to use, with no copyright worries.


ADDING YOUR OWN SOUNDS (phone or PC, tap the + button)
------------------------------------------------------
- From a video or sound: pick any clip from your camera roll or files
  (mp4, mov, mp3, wav, m4a and more). Drag the S and E handles on the
  waveform to choose the part you want, press Preview, turn on fades
  if you like, name it, pick an emoji and Save.
- Add several files: adds whole files at once, no trimming.
- From a link: paste a link to a sound or clip (a direct mp3/mp4 link or
  most soundboard websites). Your PC downloads it, then you trim it.
  YouTube/TikTok links can't be downloaded. Save the video to your phone
  first, then use "From a video or sound".
- Or drop audio files into the "sounds" folder and restart.

New sounds go into "My Sounds" (or any category you make).


CLIP THAT (save what people just said)
--------------------------------------
Tap the red CLIP button on your phone and WindUP-Board grabs the
last 10 seconds of what you heard (game + Discord). It opens in the
trimmer so you can keep just the funny bit, then it's saved in "Clips".
- Change the length (5 to 60 seconds) with the gear button on the phone.
- On the PC engine, turn on "Clip that" and set "Record from" to
  Stereo Mix.
- No Stereo Mix in the list? Turn it on: Windows Settings > System >
  Sound > More sound settings > Recording tab > right-click empty space >
  "Show Disabled Devices" > right-click Stereo Mix > Enable.
  If your PC doesn't have it at all, install VB-Audio's "VB-Cable A+B" (pay-what-you-want),
  set Discord's/the game's output to "CABLE-A Input", tick "Listen to
  this device" on CABLE-A Output (so you still hear it), and pick
  "CABLE-A Output" as "Record from".
- Nothing is saved until you press CLIP, and it never leaves your PC.
- Play fair: Discord's rules say not to record people without their
  OK. Keep it to mates who are in on the joke.


WHERE YOUR SOUNDS ARE KEPT
--------------------------
Everything you save lives on your PC, in the "sounds" folder inside
your WindUP-Board folder, with proper names and one folder per category:
    sounds\Clips\Jake's rage.wav
    sounds\My Sounds\Goal celebration.wav
Rename a sound or move it to another category in the app and the file
gets renamed/moved too. You can also drop audio files into any of these
folders yourself and they'll appear on the board next time you start it.

- Save to phone: hold a sound > "Save to phone". It downloads to your
  phone (iPhone: Files app > Downloads; Android: Downloads), ready to
  send on WhatsApp, Snapchat etc.
- Show on PC: hold a sound > "Show on PC" opens its folder on the PC.
- In the Clips tab: "Save all clips" downloads every clip as one zip.
- Back up: Settings (gear) > "Back up all my sounds" downloads a zip
  with your clips, imported sounds, favourites, volumes, emojis and
  categories. Keep it on Google Drive / iCloud / a USB stick.
- Restore: Settings > "Restore from a backup" and pick the zip. Works on
  a new PC too. Nothing gets doubled up if you restore twice.


EDITING
-------
Hold any sound (or tap the pencil, then a sound) to:
rename it, change the emoji, move it to another category, set its volume
(up to 200%), change the colour, add it to Favourites, re-trim it,
reorder it or delete it.
Deleted built-in sounds can be brought back: + > "Restore built-in sounds".


EVERY TIME YOU PLAY
-------------------
Double-click "Start WindUP-Board.bat", click "Start engine", done.
Your settings are remembered.


USING IT
--------
- Tap a sound to play it. Tap it again to restart it.
- Use the category tabs and search box to find sounds fast.
- Several different sounds can play at once.
- "Stop all" stops everything (Esc does the same on the PC).
- The mic button on the phone mutes or unmutes your voice.


TROUBLESHOOTING
---------------
- Phone says "Offline": the phone must be on the same Wi-Fi (not 4G/5G).
  Allow Python through Windows Firewall on Private networks. If your
  Wi-Fi is set to "Public", change it to "Private" in Windows settings.
- Phone says "Engine closed": open http://localhost:8765/engine on the PC.
- Nobody hears the sounds: check Discord or the game uses CABLE Output,
  and the Engine "Send sounds to" is CABLE Input.
- I can't hear myself: that's normal. Only the sounds play for you,
  not your own voice.
- Engine stops working after a while: in Chrome/Edge settings > Performance,
  add "localhost:8765" to "Always keep these sites active".
- Port already in use: close the other WindUP-Board window first.
  To change the port, set SOUNDBOARD_PORT before starting.
