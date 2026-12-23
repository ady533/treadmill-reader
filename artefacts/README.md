# Making artefacts for a book you added

"Artefacts" are what the reader shows beside a book's text, in step with your reading. These are what Franklin's
Autobiography and Macbeth come with:

- **moving maps:** a base map with a marker that travels along the route as you read, with places, little icons and a
  caption;
- **boards:** a **list**, **table** or **timeline** whose rows appear as they are read;
- **pictures:** a labelled explainer of something hard to picture, such as a boat cut open with a person for scale,
  or a small animated scene, whose parts appear with the text;
- **name cards:** tap or hover a person's name to see who they are;
- **extra cards:** tap a phrase for a short card on a food, a sum of money, an object or custom, or a book the text
  quotes. A quoted book can have its own text to open at the passage ("Read it").

This folder has everything needed to make them for a book you added with `treadmill add`. Claude Code writes them,
and the tools here check them against the book's real pages and install them. Making them is not automatic.
Expect to look at the result and ask for fixes, the way you would review anyone's work.

What is **not** here: audiobooks (they need a text-to-speech model) and modern-English versions of a book.

## What you need

- The reader, installed (`~/treadmill`; everything below assumes that folder. If you used `--dir`, use your folder,
  or set `TREADMILL_DIR`).
- `python3` (3.8 or newer). The checking and installing tools use nothing else.
- [Claude Code](https://claude.com/claude-code), installed and signed in (`claude` on your PATH). It writes the
  artefacts, and it needs web access to look facts up.
- For looking at pictures and maps, and for drawing base maps: a Python venv with Playwright (plus its Chromium,
  about 300 MB), numpy and shapely. `setup.sh` makes it in `~/treadmill/artefacts-work/.venv` (no sudo). Chromium
  sometimes needs system libraries that only root can add; `setup.sh` tells you if so.
- Internet access, the first time you draw a base map. It downloads about 25 MB of
  [Natural Earth](https://www.naturalearthdata.com) data, and for maps under 250 km across, rivers from
  OpenStreetMap.

Your work goes in `~/treadmill/artefacts-work/<book-id>/`. Re-running `install.sh` to update never touches it.
`rm -rf ~/treadmill` deletes it.

## Steps

### 1. Once: the venv

```sh
bash ~/treadmill/artefacts/tools/setup.sh
```

Add `--no-maps` if you will never draw a base map (skips numpy and shapely).

Optional: to use the interactive way (step 3a) with a ready-made skill, copy it where Claude Code finds skills:

```sh
mkdir -p ~/.claude/skills && cp -r ~/treadmill/artefacts/skill/treadmill-artefacts ~/.claude/skills/
```

### 2. Set up the book

Find the book's id: it is the folder name in `~/treadmill/site/` (also shown by `treadmill add`). Then:

```sh
python3 -I ~/treadmill/artefacts/tools/newbook.py <book-id>
cd ~/treadmill/artefacts-work/<book-id>
```

This makes the book's work folder. It holds:

- `text/` with every page's words, which phrases are copied from;
- `examples/`, finished Franklin scenes, a picture, name cards and extra cards;
- links to the tools, so you run them from this folder as `python3 -I check.py ...`;
- a `CLAUDE.md` that points Claude Code at the rules.

Run `newbook.py` again whenever you re-add or rebuild the book, so that `text/` matches its pages.

### 3. Have Claude write them: (a) interactively or (b) as fenced headless jobs

**(a) Interactively (recommended to start).** In the book's work folder, run `claude`. Then ask, for example:

> Read ~/treadmill/artefacts/GUIDE.md and SPEC.md and the examples. Then make the artefacts for pages 1-12 into
> parts/a1.json and pics/a1-*.svg, with check.py passing. Look at every picture with preview.py.

Then, in the same way:

- *"Write the name cards: names/people.json, then names.py draft and check."*
- *"Write extra cards for the foods, money and books in pages 1-12: cards/cards.json, then cards.py check."*

Claude Code asks before each command and each file it writes. You see what it does.

**(b) Headless jobs (`job.py`).** These run `claude -p` with no one watching, and fence it in. Each job:

- can write only its own output files;
- can run only the one or two checking commands it needs;
- cannot use MCP servers or your Claude Code settings;
- gets every other action refused, without asking you.

Book text and web pages are **untrusted**: a page could contain "ignore your instructions and ...". The fence is
what stops that from doing harm. Don't loosen it, and don't run these jobs with `--dangerously-skip-permissions`.
`job.py` refuses to run if your Claude Code is too old to have `--restricted`.

```sh
J="python3 -I $HOME/treadmill/artefacts/tools/job.py"
$J <book-id> plan                         # reads the book, writes PLAN.md and plan.json (chunks, base maps)
$J <book-id> write 1 12 --file a1         # scenes + pictures for pages 1-12 -> parts/a1.json, pics/a1-*.svg
$J <book-id> names                        # the who's who -> names/people.json, drafted into names/mentions.json
$J <book-id> cards 1 12                   # extra cards -> cards/cards.json
$J <book-id> map <map-id>                 # labels and draws one base map that is in maps.json (step 4)
$J <book-id> all                          # plan, then every base map and chunk of the plan (2 at a time), then merge.py
```

Options:

- `--model sonnet` is cheaper; the default is `opus`;
- `--budget 5` stops a job after $5 of API-priced usage;
- `--brief "..."` tells a `write` job what to focus on;
- `--dry-run` shows the exact `claude` command, fence included, and runs nothing.

Each job's every step is logged in the work folder's `logs/<job>.jsonl`. At the end `job.py` prints what the job made, what it cost, and anything the fence refused.

The fence lets Claude Code's own read-only commands through (such as `cat` of a file in the work folder). Everything else that is not on the job's list is refused.

### 4. Base maps (for map scenes)

A map scene needs a base map of its region in `maps.json`. Add one, then draw it. Labels are optional: seas,
regions and big rivers. The scenes put on the places that matter.

```sh
python3 -I addmap.py skye -7.2 56.9 -4.0 57.7 "Inverness to Skye"        # id, west, south, east, north (degrees)
../.venv/bin/python -I basemap.py skye maps-work/skye.labels.json        # or without the labels file
../.venv/bin/python -I mapshot.py skye maps-work/skye.png 700            # look at it
```

`python3 -I addmap.py --from-plan` adds every map in a `plan.json`. The `map` job writes the labels and draws the
map for you. Base maps have land, lakes, coast and rivers, but no streets. A town plan has to be drawn by hand, or
shown as a picture instead.

Map data: Natural Earth is public domain. OpenStreetMap rivers are © OpenStreetMap contributors (ODbL), so credit
them if you share a map that has them.

### 5. Check, look, install

```sh
python3 -I check.py parts/a1.json        # or: check.py all.  Must print OK
../.venv/bin/python -I preview.py pics/a1-boat.svg maps-work/boat.png 300 180 labels,people   # one picture, these layers on
python3 -I merge.py                      # installs every part that passes; or: merge.py parts/a1.json
python3 -I names.py check && python3 -I names.py install
python3 -I cards.py check && python3 -I cards.py install
../.venv/bin/python -I stills.py         # optional: still pictures for very old browsers that can't run the panel
```

Installing writes into `~/treadmill/.treadmill/` (`scenes/`, `people/`, `extras/`, `works/`). The running reader
picks the files up at once, with no restart.

### 6. Look at it

Open the book in the reader, e.g. `http://127.0.0.1:8777/<book-id>/p001.html`. Turn to a page with a scene and
scroll: the panel builds up as the text goes by (on the right on a laptop, at the bottom on a phone). Names and
card phrases are underlined: tap or hover them. Books you add have no audiobook, so there is no Listen page for
them. The panel follows your scrolling instead of a voice.

What to look for:

- a phrase that fires in the wrong place;
- a map that zooms to the wrong spot;
- a label too small to read on your phone;
- a fact you doubt.

Ask Claude to fix it in the part file, then run `merge.py` again. Opening the pages moves your own bookmark in that
book, as reading always does.

## Removing them

```sh
python3 -I ~/treadmill/artefacts/tools/remove.py <book-id>                  # all of the book's artefacts
python3 -I ~/treadmill/artefacts/tools/remove.py <book-id> scenes           # or only: scenes, names, cards
rm -rf ~/treadmill/artefacts-work/<book-id>                                 # and your work on it, if you want
```

A single scene: `python3 -I merge.py --drop <scene-id>`, and move its part file out of `parts/`, or the next full
merge puts it back.

## How much Claude usage it takes

Measured on a 2-page test book (about 900 words), with Opus:

| Job | What it made | Time | Turns | Cost at API prices |
|---|---|---|---|---|
| `write 1 2` (Opus) | 4 scenes (2 maps, a timeline, a table) and 1 explainer picture | 8 min | 39 | $2.20 |
| `names` (Opus) | 4 people, 8 name tags | 1 min | 11 | $0.13 |

Drawing a base map by hand (`addmap.py` + `basemap.py`) uses no Claude at all.

These figures come from a book of only two pages, so they are a floor rather than an estimate. In that run the
writer drew its picture without rendering it to look at it, which a careful job does and which costs more. A real
book costs roughly in proportion to the pages that get artefacts. `--model sonnet` costs less and draws less well.
On a Claude subscription, the dollar figures `job.py` prints are API prices: they show what share of your usage a
job took, not a bill.

## What is left out, and why

- **The automatic run.** In the original setup, a timer started the whole chain (plan, maps, writers, install)
  for every new book once its audiobook was ready. `job.py all` is that chain, started by hand. The timer, the
  audiobook gate and the reading-order queue were dropped.
- **Fetching works from many sources.** `cards.py` downloads one plain-text file per work, over https (Project
  Gutenberg is the usual source). Scans, PDFs and cleaned-up OCR text are not handled.
- **Town street maps.** Franklin's Philadelphia and London were drawn by hand from historical and OpenStreetMap
  street data. There is no tool for that here.
- **Modern English and audio** (see the top).

## Where the rules are

- [GUIDE.md](GUIDE.md): what is worth making, and the quality bar.
- [SPEC.md](SPEC.md): every file format.
- [prompts/](prompts): what each headless job is told.
- [skill/](skill/treadmill-artefacts/SKILL.md): the same steps as a Claude Code skill.
- [tools/](tools): the tools; each one explains itself at its top, or when run with no arguments.
