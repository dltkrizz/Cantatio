# Cantatio matching

From the repository folder in PowerShell:

```powershell
Project/.venv312/Scripts/python.exe Project/test.py
```

Both entry points show a themed startup splash while the main window initializes,
then reveal the workspace automatically. The startup splash is separate from the
score-import loading screen.

In the editor, open a score and click **Match music** to open the controls beside
the sidebar button. Close the panel to keep following the score, then click
**Match music** to reopen it. Start a live match or choose a performance file. A pointer marks
the estimated position on the printed notes, and **Follow position** scrolls the
sheet as you play. Use **Stop** to end an active match. **Done** in Settings
returns to the page you were using.

Run `Project/mai.py` to open the standalone matching workspace.

**Settings** opens appearance preferences in either window. Choose **Light**,
**Dark**, or **Midnight**; changes apply immediately to every open Cantatio window.
The theme is saved in `Project/.cantatio-settings.json` for the next launch.
Appearance choices are preview cards arranged side by side. Theme changes apply
directly without screenshot captures or full-window animations.
Score paper remains white for readability. In the editor, **Ctrl+,** opens Settings.
Move the pointer over a measure to darken that bar slightly. Hover feedback works
on imported pages and the blank template, follows scrolling, and clears on leaving.

In the editor, **Open score** opens an import panel. Click **Add file** or drop a
MusicXML, MIDI, PDF, or scan image onto the app on Windows while the panel is open. A loading
screen shows rendering progress and lets you cancel; cancelling or a failed
import keeps your previous score. **Ctrl+O** opens the panel and **Esc**
closes it or cancels the active import. The right sidebar shows the page and note counts.

PDF and image recognition runs on your computer with Audiveris. Install the
Windows console package, or set `CANTATIO_AUDIVERIS` to the full path to
`Audiveris.exe`. Cantatio also detects an engine extracted under
`Project/.tools/audiveris`. Supported scan formats include PDF, PNG, JPEG,
TIFF, BMP, and WebP. After import, review the recognized notes, then use
**Save MusicXML** in the right sidebar to export the score.
[Audiveris releases](https://github.com/Audiveris/audiveris/releases)

Verovio engraves the original MusicXML with music glyphs, rhythmic spacing,
beams, rests, chords, ties and multiple voices. All pages appear in the scrollable
sheet. MIDI is converted to written notation first; use MusicXML when you have it
to preserve the original notation.
Use the mouse wheel to scroll the sheet vertically, or **Shift+wheel** horizontally.
Zoom with **Ctrl+wheel** or the right sidebar’s **−** and **+** buttons. Click the
percentage to reset to 100%. Press **F11** to toggle fullscreen in the editor.
Open **Piano** from the left sidebar and choose a tempo. Select a keyboard under
**MIDI input** and play a note to start the take, or press **Record** to start the
playhead before playing. Notes appear on the score as you play. Press
**Stop recording** to engrave the take. **Save MusicXML** exports the notes, chords, and
rests. Recording snaps note timing to a sixteenth-note grid in 4/4.
In the matching preview, the wheel scrolls time and **Shift+wheel** scrolls pitch.
Manual scrolling switches off **Follow position**; re-enable it to follow the cursor.

1. **Open score**: MusicXML (`.musicxml`, `.xml`, `.mxl`) or MIDI.
2. Select **MIDI** or **Audio**. **Refresh** rescans live input devices.
3. For live input, select a keyboard/MIDI port or microphone and click **Start live**.
   **Default** uses the backend's default microphone or first available MIDI port.
4. For a recording, click **Match file**. MIDI accepts `.mid`/`.midi`; audio accepts
   `.wav`, `.flac`, `.ogg`, `.mp3`. File matching ignores the live device selection.
5. **Stop** ends the worker and releases its device. Starting again begins a new session.

The beat/pitch preview shows actual score notes, highlights notes at the estimated
position, and follows the cursor horizontally. Uncheck **Follow position** to scroll
manually. The progress bar indicates score position, not playing accuracy. Repeats
are followed on the written timeline; repeat expansion is disabled so the cursor
and follower share the same coordinates.

Create a local Python 3.12 environment from the repository root:

```powershell
py -3.12 -m venv Project/.venv312
Project/.venv312/Scripts/python.exe -m pip install -r Project/requirements.txt
```

Audio reference generation also requires a working native **FluidSynth** installation
and SoundFont accessible to pymatchmaker. If unavailable, MIDI matching can still be
used. Device and dependency failures appear in the workspace status.

Regression checks (including a generated MIDI performance matched to the sample score):

```powershell
cd Project
.venv312/Scripts/python.exe -m unittest test_matching -v
.venv312/Scripts/python.exe -m unittest test_sheet -v
.venv312/Scripts/python.exe -m unittest test_loading -v
```
