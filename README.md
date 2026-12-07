# PDF Narrator

PDF Narrator is a small desktop reader for PDFs that have a separate,
timestamped narration script. It reads the script aloud with a natural neural
voice and, while it speaks, highlights the matching words or region on the PDF
page.

The app uses its own lightweight PDF viewer instead of injecting overlays into
your default PDF reader. That keeps the PDF untouched and makes synchronized
highlighting reliable across platforms.

## What it does

- Plays a `.txt` narration script with an expressive pace, paragraph pauses,
  and inline pauses.
- Moves to the correct PDF page and highlights text, a rectangle, or a whole
  page in sync with the narration.
- Uses Microsoft Edge's online neural voices by default, with an offline system
  voice fallback.
- Caches generated audio, so replaying a script is instant.
- Gives you **Go**, **Go back**, and **Pause** transport controls. Tag cues with
  `[tag: ...]` and the Go buttons jump between those sections.
- Lets you jump to any cue, pause/resume, and choose whether timestamps are
  respected.
- Can ask Claude Code to read a PDF and draft the matching narration with the
  project's writing guidelines.

## Requirements

- Python 3.10 or newer with Tk support.
- `pip` and `venv`.
- A directory on `PATH` for the `pdf_reader` command. `setup.sh` installs it
  into `~/.local/bin` by default.
- An internet connection for the default Edge neural voice. The offline
  `--engine system` mode does not need one.
- An audio output device.
- For `pdf_reader --create NAME`: the Claude Code CLI (`claude`) installed and
  signed in. Creating a narration uses your Claude usage.

The app has been tested on Linux. The libraries it uses also support macOS and
Windows.

## Quick start

From this directory:

```bash
./setup.sh
./run_example.sh
```

`setup.sh` creates `.venv`, installs the Python packages, checks that Tkinter
is available, and installs the `pdf_reader` command in `~/.local/bin`
(override the location with `PDF_NARRATOR_BIN_DIR`). `run_example.sh` opens the
bundled demo PDF and script.

Launch the app with an empty window and choose your own files:

```bash
pdf_reader
```

Open a matching PDF/script pair in the current folder:

```bash
pdf_reader paper .
```

This looks for `paper.pdf` and `paper.txt` in the current folder. The folder
argument is optional, so `pdf_reader paper` does the same thing. You can also
open a pair in another folder:

```bash
pdf_reader paper ~/papers
```

The PDF and narration script must share the same base name: `name.pdf` and
`name.txt`. You can still pass two explicit file paths:

```bash
pdf_reader path/to/document.pdf path/to/narration.txt
```

`pdf_reader` works from any directory when `~/.local/bin` is on your `PATH`;
you can also run `./pdf_reader` from this folder. If the command is missing,
rerun `./setup.sh`.

### Create the narration with Claude Code

If you have a PDF but no narration yet, `--create` finds the PDF and asks
Claude Code to write the matching script with
[guidelines.md](guidelines.md):

```bash
pdf_reader --create paper
```

With a bare name, it looks for `paper.pdf` in the current folder. You can also
pass a PDF path or a path without the extension:

```bash
pdf_reader --create ~/papers/paper.pdf
pdf_reader --create ~/papers/paper
```

The default is a **concise guided read**: a full walkthrough of the text with as
many cues per page as the content needs, about 220 words per page. It is not a
synopsis and not a figure tour; the difference from `--detailed` is density, not
coverage. Claude narrates up to ten pages per non-interactive run (six pages
with `--detailed`). The program extracts each page's text with PyMuPDF and
sends it in the prompt with tools disabled, so a text PDF costs one model turn
instead of a Read round trip and page images. Documents that need more than one
batch run their batches in parallel, four at a time by default; set
`PDF_NARRATOR_PARALLEL` to lower or raise that limit. The program merges the
parts in page order. PDFs with no usable text layer (scans) fall back to
Claude's Read tool, which can render the pages. If a provider enforces a lower
response limit, a batch that overflows is split in half and retried, so the run
still completes. For the denser treatment described in the guidelines, add
`--detailed`:

```bash
pdf_reader --create paper --detailed
```

Generation runs the `claude` CLI non-interactively and consumes Claude usage.
The PDF's content is sent to the Claude service for this step. Before starting,
`--create` prints a rough time estimate based on the PDF's page count and mode.
While it runs, it streams Claude's progress. For a single-run document, while
Claude is thinking, the progress lines also include an estimated percentage of
the expected time, in 5% steps. Claude runs with customizations disabled; on a
text PDF it receives the extracted pages directly and has no tools, and on a
scan it gets only the Read tool. It returns the narration as plain final text,
and the program writes the file itself. The child process inherits your model
and endpoint, but its reasoning budget is capped at 4,000 tokens by default so
an adaptive-thinking model cannot spend the entire response thinking. Set
`MAX_THINKING_TOKENS` in your environment to override that cap. Afterwards the
program checks the script's syntax and page ranges against the PDF. A
structurally invalid script gets one automatic repair attempt. A highlight
target that does not resolve is shortened to a phrase that does, clamped to the
page, or dropped with a warning, so one imperfect target cannot discard a whole
narration. If the existing `paper.txt` should be replaced, pass `--force`:

```bash
pdf_reader --create paper --force
```

Without `--force`, an existing description is left untouched. If the script
cannot be installed, no `.txt` is replaced; at most one candidate is kept beside
it as `paper.txt.invalid` for inspection.

### Tab completion (Bash)

`setup.sh` installs a Bash completion file in
`~/.local/share/bash-completion/completions/pdf_reader`. Start a new terminal,
or load it into the current one:

```bash
source ~/.local/share/bash-completion/completions/pdf_reader
```

Tab then completes option names, PDF base names for `--create`, script names,
and folders. For example, typing `pdf_reader --create pa` and pressing **Tab**
finds `paper.pdf` and completes the base name `paper`.

The first time a script is played, the neural voice clips are generated and
cached. The included demo takes roughly half a minute on a typical connection;
later playbacks start immediately from the cache. Audio is cached in
`~/.cache/pdf-narrator` (or `$XDG_CACHE_HOME/pdf-narrator`).

## Using the app

1. Click **Open PDF…** and select your PDF.
2. Click **Script…** and select the timestamped `.txt` file.
3. Wait for the status bar to say **Voice ready**.
4. Press **Play** (or the space bar).

If you launch the app with both files on the command line, for example
`pdf_reader paper .`, playback starts automatically as soon as the voice is
ready. **Stop** (or **Esc** outside full screen) cancels the pending start.

The transport row has these controls:

- **Go** and **Go back** — jump to the next or previous tagged cue (or the next
  or previous cue if the script has no tags). If narration is playing, it
  continues from the new cue; if it is paused, it stays paused at the new cue.
  Pressing either button from idle starts playback there.
- **Play** — start from the beginning, or resume after a pause.
- **Pause** — pause the current narration. The Play button changes to
  **Resume** so you can continue exactly where you stopped.
- **Stop** — end playback and return to the idle transport state.
- **Full screen** — enter full screen with the top controls hidden. Move the
  pointer to the top edge to reveal them. Press **Escape** or **F11** to leave
  full screen.

The top toolbar also has **Respect timestamps**: when checked, a cue never
starts before its timestamp. When unchecked, cues play back-to-back.

Elsewhere in the window:

- **Narration panel** — the **Hide panel** / **Show panel** button in the top
  toolbar collapses or restores the cue list and detail pane on the right.
  **Ctrl+B** does the same.
- **Cue list** — select a cue to preview its narration and target; double-click
  it (or use **Play from this cue**) to start there. The **Tag** column shows
  which cues are navigation markers.
- **Page controls** — previous/next page, fit width, and zoom. You can still
  browse the PDF manually while narration is paused.
- **Reload script** — re-read the `.txt` file after editing it.
- **Help → Script format & shortcuts** — the full syntax reference inside the
  app.

In both timestamp modes, speech never overlaps: if a narration runs longer than
the gap between two timestamps, the next cue starts as soon as the current one
finishes. Timestamps are minimum start times, not hard cuts.

### Keyboard shortcuts

| Key | Action |
| --- | --- |
| `Space` | Play / pause |
| `Escape` | Exit full screen, or stop playback when not in full screen |
| `F11` | Enter / leave full screen |
| `Ctrl+B` | Show / hide the narration panel |
| `Ctrl+Left` | Go back to the previous tagged cue |
| `Ctrl+Right` | Go to the next tagged cue |
| `Left` / `Right` | Previous / next page |
| `Ctrl+O` | Open PDF |
| `Ctrl+Shift+O` | Open narration script |
| `Ctrl+F` | Fit page width |
| `Ctrl++` / `Ctrl+-` | Zoom in / zoom out |

## Narration script format

A script is a UTF-8 text file. Each cue starts with a timestamp in `[MM:SS]` or
`[HH:MM:SS]` format, followed by directives and then the words to speak. Give
the script the same base name as its PDF and keep both files in the same
folder, for example `paper.pdf` with `paper.txt`. If you are using an AI agent
to write the narration, give it [guidelines.md](guidelines.md), which covers
the naming convention, how to explain the author's argument and figures, and
the complete file syntax. You can print the guide with:

```bash
pdf_reader --guidelines
```

Here is the bundled example:

```text
# PDF Narrator example script

[00:00] [page 1] [tag: Introduction] [text: "Exploring the Solar System"] Welcome to this short tour of the solar system. We'll begin with one star and its family of eight planets, then move outward from the rocky inner worlds to the cold giants at the edge.

[00:12] [page 1] [text: "eight planets"] Our solar system is home to eight planets, bound to the Sun by gravity. {pause: 0.35} Four are small and rocky, with solid surfaces.

[00:25] [page 2] [tag: Inner planets] [text: "The Inner Planets"] Let's begin close to the Sun, where four rocky planets share a crowded neighborhood.

[00:34] [page 2] [rect: 0.07 0.57 0.93 0.90] This chart compares their average distance from the Sun.

[00:45] [page 3] [tag: Outer planets] [image: 0.07 0.25 0.93 0.63] The outer planets are separated by vast distances.
```

### Cue rules

- A line without a timestamp continues the previous cue. Blank lines create a
  short paragraph pause.
- Comments begin with `#` and are ignored.
- Page numbers are inherited: after `[page 2]`, later cues stay on page 2 until
  a new `[page N]` directive appears.
- At most one highlight target and one `[tag: ...]` may be used per cue.
- Timestamps must not go backwards. Milliseconds (for example `[00:12.500]`)
  and SRT-style ranges (`[00:12 --> 00:18]`, where only the start is used) are
  also accepted.
- Directives may be written as `[p3]` as a shorthand for `[page 3]`.

### Highlight directives

| Directive | Meaning |
| --- | --- |
| `[page N]` | Show page `N`. Required on the first cue. |
| `[text: "words"]` | Search the page's text layer and highlight every occurrence. Search is case-insensitive and tolerant of extra whitespace. |
| `[rect: x0 y0 x1 y1]` | Highlight a rectangle using fractions of the page (`0` to `1`, origin at the top-left). |
| `[image: x0 y0 x1 y1]` | Same as `rect`; a descriptive alias for charts, diagrams, and pictures. |
| `[box: x0 y0 x1 y1]` | Highlight a rectangle using PDF points, matching coordinates reported by PDF tools. |
| `[whole page]` | Outline the entire page. |
| `[none]` or `[clear]` | Show the page without a highlight. |
| `[tag: "Name"]` | Mark the cue as a Go / Go back destination. |
| `[pause: 0.8]` | Wait an extra 0.8 seconds after this cue before the next one. |

For a scanned PDF with no text layer, use `[rect: ...]`, `[image: ...]`, or
`[box: ...]` rather than `[text: ...]`. A text target that is not found still
plays the narration and shows a warning in the status bar.

### Tagged navigation

Add `[tag: Name]` to the cues you want to treat as stops:

```text
[00:00] [page 1] [tag: Introduction] Welcome to the tour.
[00:20] [page 2] [tag: Inner planets] The rocky worlds...
[00:45] [page 3] [tag: Outer planets] The giant worlds...
```

The **Go** button (or `Ctrl+Right`) jumps to the next tagged cue, and **Go
back** (or `Ctrl+Left`) jumps to the previous one. The same names appear in the
Tag column of the cue list. If a script has no tags at all, the two buttons
step through every cue instead, so they still work while you are drafting.

If narration is playing when you jump, it continues from the new tag. If it is
paused, it stays paused at the new tag; press **Resume** to continue. Using
either button from idle starts playback from that cue.

### Inline pauses

Use `{pause: 0.5}` or `{break: 500ms}` inside the narration to split it at that
point. Paragraph breaks in the script are spoken with a slightly longer pause,
which keeps longer passages from sounding rushed.

## Voice options

The default voice is `en-US-AvaNeural` from Edge TTS. It is a natural,
neural-sounding online voice.

```bash
# List available Edge voices
.venv/bin/python pdf_narrator.py --list-voices

# Pick a different voice
.venv/bin/python pdf_narrator.py document.pdf script.txt \
    --voice en-GB-SoniaNeural

# Slow the voice down or speed it up (-50 to +100 percent)
.venv/bin/python pdf_narrator.py document.pdf script.txt --rate -10

# Use the offline system voice only
.venv/bin/python pdf_narrator.py document.pdf script.txt --engine system
```

`--engine auto` (the default) tries Edge TTS and falls back to the system voice
if the network or service is unavailable. The offline backend uses `pyttsx3`,
which on Linux uses `espeak-ng`; install it with your package manager if it is
missing.

Changing the engine, voice, rate, or narration text creates new cache entries;
unchanged lines are reused.

Other command-line options:

| Option | Meaning |
| --- | --- |
| `--engine auto\|edge\|system` | Choose the voice backend. |
| `--voice NAME` | Edge TTS voice name. |
| `--system-voice TEXT` | Substring of the offline voice id/name to use. |
| `--rate PERCENT` | Speech rate adjustment from `-50` to `100`. |
| `--cache-dir PATH` | Override the audio cache directory. |
| `--no-timestamps` | Start in back-to-back playback mode. |
| `--create NAME` | Use Claude Code to create a concise guided-read `NAME.txt` from `NAME.pdf`; long documents are split into page batches that run in parallel and merge automatically. |
| `--detailed` | With `--create`, write the denser full narration instead of the concise guided read. |
| `--force` | With `--create`, replace an existing `NAME.txt`. |
| `--guidelines` | Print the narration-writing guidelines and exit. |
| `--list-voices` | Print Edge voices and exit. |
| `--version` | Print the version and exit. |

## Troubleshooting

**“Voice engine unavailable” or the voice indicator stays on “Preparing”.**  
The first time a script is played, every narration segment has to be
synthesized before playback can start. The status bar shows
`Generating voice N/M...` while this happens; a long script can take a few
minutes on a slow connection. Edge TTS needs internet access. Check your
connection, or run with `--engine system` for an offline voice.

**The offline voice is missing or silent.**  
On Linux, install `espeak-ng` (for example,
`sudo apt install espeak-ng`). On other platforms, ensure the system has a TTS
voice installed.

**Tkinter is missing.**  
Install the Tk package for your Python distribution. On Ubuntu/Debian:
`sudo apt install python3-tk`.

**No matching text is highlighted.**  
The PDF may be a scan without a text layer, the phrase may span a line break,
or the spelling may differ. Try a shorter phrase, or use a `rect`, `image`, or
`box` target instead.

**The app opens but there is no sound.**  
The app waits for you: after the status bar says **Voice ready**, press
**Play** (or the space bar) to hear the narration. If it never reaches
**Voice ready**, see the “Preparing” entry above. Otherwise check that an
audio output device is available and that the system volume is up; audio is
played through pygame's mixer.

**Encrypted PDFs are not supported.**  
Remove the password protection first, then reopen the file.

**`pdf_reader --create` says “Claude Code CLI not found”.**
Install the `claude` command, run `claude` once to sign in, and check that
`claude --version` works in the same terminal.

**`pdf_reader --create` says “Not logged in · Please run /login”.**
Run `claude` once in a terminal and sign in, then retry. `--create` uses the
same Claude Code login and settings as `claude` itself. If you saw this with an
older copy of this project, update it: that version passed `--restricted`,
which made Claude Code ignore the settings that hold the login. The flag has
been removed while `--safe-mode` and the restricted tool policy remain.

**Claude could not create the narration, or the generated script is not
valid.**
Check that `claude` is signed in and has network access. The error includes
Claude's recent output. A structurally invalid script gets one automatic repair
attempt; if it still fails, the error lists the remaining problems and the
candidate is kept as `NAME.txt.invalid`. Inspect it, or rerun with `--force` to
try again. The existing `NAME.txt` is never replaced by an invalid candidate.

**Claude's response exceeded the output token maximum.**
`--create` normally recovers by splitting the affected page batch in half and
retrying it. The error is only reported if even a single page overflows the
provider's response limit, which is unusual. In that case rerun without
`--detailed`; if your provider supports a larger response, set
`CLAUDE_CODE_MAX_OUTPUT_TOKENS` and rerun.

**`pdf_reader: command not found`.** Run `./setup.sh` again to install the
command, or add `~/.local/bin` to your `PATH`. You can always launch it with
`./pdf_reader` from this folder.

**Tab completion does not work.**
Completion is installed for Bash. Start a new terminal after running
`./setup.sh`, or source the file shown by the setup output. If the completion
directory is not loaded by your shell, source
`completions/pdf_reader.bash` from this repository directly.

## Development

Run the test suite:

```bash
.venv/bin/python -m unittest discover -s tests -v
```

Regenerate the bundled demo PDF after changing its generator:

```bash
.venv/bin/python examples/make_example_pdf.py
```

### Project layout

```text
pdf_reader             Installed command-line launcher
pdf_narrator.py        Python entry point
guidelines.md          AI-authoring guide for narration scripts
narrator/app.py        Tkinter application and UI wiring
narrator/creator.py    --create pipeline (PDF lookup, Claude invocation, validation)
narrator/script_parser.py  Timestamped script parser
narrator/speech.py     Edge TTS / offline speech generation and caching
narrator/player.py     Threaded playback controller
narrator/pdf_view.py   PDF rendering and highlight overlay
narrator/models.py     Shared data models
completions/           Bash Tab completion for the pdf_reader command
examples/              Demo PDF, narration script, and PDF generator
tests/                 Parser, CLI, creator, and example integration tests
```
