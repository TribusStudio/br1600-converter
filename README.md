# BR-1600CD → Logic Pro

Converts Boss BR-1600CD song folders (from a USB backup) into a Logic Pro project, and converts the raw `.VR8`/`.001` audio to WAV. Runs on macOS (Apple Silicon) and Windows 11.

## Download

Get the latest build from [Releases](https://github.com/TribusStudio/br1600-converter/releases):

- `BR1600-to-Logic-<version>-macOS-arm64.zip`: unzip and open `BR1600 to Logic.app`. It is ad-hoc signed but not notarized, so the first time Control-click the app and choose **Open** (or run `xattr -dr com.apple.quarantine "BR1600 to Logic.app"`).
- `BR1600-to-Logic-<version>-Windows-x64.exe`: a single executable. Windows SmartScreen may warn because it is unsigned; choose **More info ▸ Run anyway**.

Both bundle their own Python, Tk and drag-and-drop support, so nothing needs to be installed.

## Using it


The app (or `br1600_to_logic.py` from source) turns a BR-1600CD song folder from a USB backup into a Logic Pro project. It reads the raw `.BR2` and `.VR8` files directly; you do not need to convert audio first.

Everything is written to a **new output folder**, by default `<song> - Logic Export` next to the song folder. The BR-1600 folder is only read, never changed, and the app refuses an output folder inside it.

| Output | What it is |
|---|---|
| `<name>.fcpxml` | The arrangement. In Logic Pro: **File ▸ Import ▸ Final Cut Pro XML…** |
| `<name> Media/` | Every WAV the project uses, converted from the `.VR8` files (or copied from WAVs you already made) |
| `<name> - BR-1600 manifest.md` / `.json` | Song name, tempo, V-track names, pan, mute, EQ, sends, compressor and effects, with steps for applying them in Logic |
| `<name> - import report.txt` | Every clip with its position and in-point |

Requirements for running from source: Python 3.9+ with Tkinter. The optional `pip install tkinterdnd2` adds Finder drag-and-drop. The Mac app includes everything.

```
python3 br1600_to_logic.py
```

### Logic project tab

1. Drag the BR-1600 song folder from Finder onto the first field, or click **Browse BR2…**. You can also use a whole backup folder; every song inside it is listed in the *Song* drop-down. The BR-1600 files in the song are listed with what each one contains.
2. *Existing WAVs* is optional. Leave it empty to convert straight from the `.VR8` files. If you point it at WAVs you already made, those are copied instead.
3. Check the project name (taken from the song name stored on the BR-1600) and the output folder, then the preview. Each clip shows whether its audio will be converted or copied.
4. Click **Generate Logic project**. **Write manifest only** writes just the manifest.

Options: *Only the V-track each track plays* leaves out the alternate V-tracks. *Also add unused takes* adds takes that were recorded over or removed, on extra tracks.

### Convert audio tab

A plain batch converter that replaces the separate `br1600_wav_converter` app. Pick or drag a `.VR8` file or a folder (optionally with sub-folders) and choose an output folder; it defaults to `<folder> - WAV` next to the source. The WAVs are 16-bit mono PCM at 44.1 kHz and contain exactly the device's audio. It also handles raw takes with a numeric extension such as `TK024E00.001`, which the BR-1600 sometimes leaves behind (typically for a take that was cut short).

### Inspect files tab

For reviewing what each `.BR2` file holds and deciding whether it is worth carrying into Logic. The left column lists the song's `.BR2` files with what each one contains. Select one and press **Decode** (or double-click it). The right column then shows:

- **Data:** the decoded contents as tables (pick a table from the drop-down), e.g. the take pool and playlists, every song parameter with its stored and on-screen value, effect-patch banks, user pattern and loop-phrase slots, or rhythm-arrangement steps.
- **What it means:** a plain-language explanation and a verdict: *Used by the converter*, *Useful as instructions*, *Potentially useful (needs more decoding)*, *No Logic equivalent* or *Empty in this song*.

**Save findings…** writes the current file's findings as Markdown, and **Decode all and save report…** writes one review document for every file. The folder follows the song chosen on the Logic project tab, or can be browsed or dragged in. Files are only read.

Rhythm arrangements are decoded as far as their step positions; what each step's code bytes mean (pattern, section, chord) is not documented yet. Preset drum patterns live in the BR-1600CD's ROM, so only user-programmed patterns could ever become MIDI.

### What is read from the song folder

- `EVENTLST.BR2`: a take pool (every take ever recorded) followed by one playlist per track/V-track (16 × 16). The playlists are the clips exactly as the device plays them, already cut up by punch-ins, copies and moves, each with its own in-point into the source file. Each playlist becomes one Logic track named `Track NN VMM <V-track name>`, with ` (alt)` added when the BR-1600 plays a different V-track on that track. The record layout is documented in `br1600/eventlist.py`.
- `SONGPRM.BR2`, `SONGINFO.BR2`, `SONGSYS.BR2`: text parameter files with V-track names, the active V-track per track, pan, mute, EQ, sends, compressor, loop effects, tempo, rhythm, input and system/MIDI settings. These go into the manifest.

The manifest's **Settings explained** section translates every one of those parameters into the name and value the BR-1600CD shows on screen (for example `LFX_REV_TIME = 20` becomes reverb TIME 2.0 s), what it does, and the page in the BR-1600CD *Owner's Manual* (OM) or *Basic Operation* (BO) that describes it. Each translation is labelled with how far it can be trusted:

- **confirmed:** the conversion matches the manual's documented range *and* its factory default, checked against a real song.
- **inferred:** the conversion fits the documented range or option list but has not been independently confirmed.
- **raw:** the manual explains what the setting does, but not how the device stores the number (for example the EQ frequency and compressor ratio steps), so the stored number is shown.
- **undocumented:** an internal value the manuals do not describe.

The full untranslated dump stays at the end of the manifest, and both views are in the `.json`. The catalog lives in `br1600/paramdocs.py`; improving a `raw` entry only needs a decoder and a status change there. The manuals used are on ManualsLib: [Owner's Manual](https://www.manualslib.com/manual/920812/Boss-Br-1600cd.html) and [Basic Operation](https://www.manualslib.com/manual/361353/Boss-Br-1600cd.html).
- `FILEINFO.BR2`: the device's directory of the song's files and their sizes, used to spot missing or truncated audio.
- `SCENE.BR2` and `MARKER.BR2` are checked for content. Fader levels are only stored inside scenes, because the BR-1600's faders are physical.
- The remaining `.BR2` files (effect patches, rhythm patterns, V-LINK and so on) are listed in the manifest but not decoded; they have no Logic equivalent.

Tracks 9/10, 11/12, 13/14 and 15/16 are the device's stereo pairs, so they arrive as separate hard-panned L and R mono tracks. Clip positions and in-points are sample accurate.

Command-line use: `python3 br1600_to_logic.py --cli SONG_DIR [OUT_DIR] [--wavs DIR] [--name NAME] [--active-only] [--include-unused] [--manifest-only]`. Tests: `python3 -m unittest discover -s tests`.

## Building and releases

The version lives in one place: `__version__` in `br1600/__init__.py` (semantic versioning, starting at 0.0.1). It appears in the window title, `--version`, the Mac app's Info.plist and the artifact names.

GitHub Actions (`.github/workflows/build.yml`) runs the tests and builds the Mac app (on an Apple Silicon runner) and the Windows exe for every push and pull request; the builds are attached to each run as artifacts. To publish a release, bump `__version__`, merge, then tag the commit with the matching version:

```
git tag v0.0.1 && git push origin v0.0.1
```

The workflow checks that the tag matches `__version__` and creates a GitHub Release with both downloads.

To build the Mac app locally, run `./build_mac.sh`. It needs Homebrew `python@3.14` and `python-tk@3.14`, or set `PYTHON=` to another Python that has Tkinter. It creates a private `.venv-build` with PyInstaller and tkinterdnd2, runs the tests, and writes the app and zip to `dist/`.

## Credits and acknowledgement

This application exists because of [br1600conv](https://github.com/Krakenpine/br1600conv) by Lauri Pekkarinen ([@Krakenpine](https://github.com/Krakenpine)), the original BR-1600CD to Reaper converter. It opened the door by working out that `.VR8` files are raw 16-bit 44.1 kHz audio and by doing the first reverse engineering of `EVENTLST.BR2`, showing how the BR-1600 places its takes on the timeline. Everything here builds on that groundwork. Thank you, Lauri.

This version rewrites the parsing with a corrected and extended layout (documented in `br1600/eventlist.py`), and adds the Logic Pro export, the settings manifest and the file inspector. It is released under the same MIT license as the original; see `LICENSE`.
