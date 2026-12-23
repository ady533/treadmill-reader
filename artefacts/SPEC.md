# Artefact formats

The contract between what you write and what the reader shows. `check.py`, `names.py check` and `cards.py check`
test every rule that can be tested; this page says what they mean. Real, finished examples from Franklin's
Autobiography are in each book's `examples/` folder (made by `newbook.py`).

## Where the files go

In the book's work folder, `<install>/artefacts-work/<book>/`:

| What | You write | Installed by | Into the reader's data folder (`<install>/.treadmill/`) |
|---|---|---|---|
| maps, lists, tables, timelines, pictures | `parts/<prefix>.json`, `pics/<prefix>-<name>.svg` | `merge.py` | `scenes/<book>.json`, `scenes/<book>/pic-<id>.json` |
| base maps | `maps.json` (via `addmap.py`), `maps-work/<map>.labels.json` | `basemap.py` | `scenes/<book>/<map>.json` |
| name cards | `names/people.json` (then `names.py draft` makes `names/mentions.json`) | `names.py install` | `people/<book>.json` |
| extra cards | `cards/cards.json`, `cards/pics/*.svg` | `cards.py install` | `extras/<book>.json`, `extras/<book>/pics/`, `works/<book>/` |

The page texts to copy phrases from are `text/pNNN.o.txt` (the original) and `text/pNNN.m.txt` (modern English,
only if the book has a modern version; books you add yourself have none).

## Scenes: what all kinds share

A **scene** is a panel beside the text that builds up in step with the reading: on a laptop it sits on the right,
on a phone it is a band at the bottom. On the Listen page it follows the spoken word; on a reading page it follows
the scrolling. Only one scene shows at a time.

```json
{"scenes": [
  {"id": "boston-to-philadelphia", "title": "Boston to Philadelphia, October 1723", "map": "colonies",
   "start": {"p": 19, "o": "I then thought of going to New York", "m": "I then thought of going to New York"},
   "end":   {"p": 21, "o": "landed at the Market-street wharf", "m": "landed at the Market Street wharf"},
   "events": [
     {"p": 19, "o": "was taken on board privately", "m": "was taken on board secretly",
      "cap": "Collins smuggles him aboard a New York sloop.", "clock": "Day 1"}
   ]}
]}
```

- `id`: lower-case letters, digits and `-`, unique in the book. `title`: shown at the top of the panel.
- **Anchors** (`start`, `end` and every event): `p` is the page number; `o` / `m` is a phrase of 3-8 words copied
  **word for word** from that page's original / modern text. Case and punctuation don't matter; the words do.
  If the book has a modern version, every anchor needs both; if not, `o` only.
  - It fires when the reading reaches the phrase's **first** word (`end`: once its **last** word is read).
  - It must occur once on its page; if it repeats, make it longer or add `"nth": 2` (`nth_o` / `nth_m` when
    the two versions differ).
- Scenes must not overlap in the text, and their events run forward through it. A scene may cross pages.
- A gap of up to about 80 words to the next scene keeps the panel up; so either join scenes closely or leave a
  real gap.
- Every event has `cap`: the caption while it is current. At most 90 characters, present tense, plain everyday
  words, one concrete thing. Add what the eye can't get from the sentence (a distance, an age, what it is today).
- Optional on any event: `clock` (a small corner label kept until changed, e.g. "Day 2 · night", "1729"),
  `src` (where a fact comes from).

## kind "map" (the default)

A base map from `maps.json` with a marker that travels along a route as the text is read, places that light up,
little icons where things happen.

```json
{"id": "boston-to-philadelphia", "map": "colonies", "start": {...}, "end": {...},
 "places": {
   "boston": {"name": "Boston", "ll": [-71.0589, 42.3601], "src": "where the coordinates came from"},
   "beach":  {"name": "Stony beach", "ll": [-73.98, 40.575], "guess": true, "note": "the text only says Long Island"}},
 "route": [
   {"mode": "sail", "pts": [[-71.05, 42.36], [-70.2, 42.0], [-73.98, 40.575]]},
   {"mode": "walk", "pts": [[-73.98, 40.575], [-74.2, 40.5]]}],
 "events": [
   {"p": 19, "o": "...", "m": "...", "at": "boston", "cam": [-73.0, 41.2, 420], "icon": "sloop", "cap": "..."},
   {"p": 19, "o": "...", "m": "...", "at": "beach", "hold": true, "cap": "..."}]}
```

- Coordinates are always `[longitude, latitude]` (longitude first; west and south are negative) and must lie
  inside the map's `ll_box`.
- `places`: labelled dots shown while the scene is up. `guess: true` draws a "roughly here" ring instead of a dot;
  give a `note`. Give `src` for real coordinates. Never invent a precise location.
- `route`: legs in order, each `mode` one of sail, ship, boat, row, walk, ride, coach, swim; each leg starts at the
  previous leg's last point. Put every place the marker stops at **exactly** as a route point. Follow water on
  water and roads or rivers roughly on land. A scene without a route just moves the marker between places.
- Events:
  - `at`: a place id or `[lon, lat]` on the route: where the marker is when the phrase is read. Between two events
    the marker travels in step with the words read in between. `"hold": true` = stay put through a digression and
    travel only in the last dozen words before the next event. No `at` = the marker doesn't move.
  - `cam`: `[lon, lat, width in km]`: what the camera shows from this event on. The first event should set one.
    Zoom in for detail (40 km for a harbour, 3 km for a town) and out for long legs.
  - `icon`: a small picture at the event's place (or at `icon_at: [lon, lat]`); it stays for the rest of the scene.
    Only names in `icons.json`.
  - `night: true` darkens the map until an event sets `night: false`.
  - `pic`: switch the panel to a picture (`"pic": "a1-beach"`) and back to the map (`"pic": ""`).
- `shapes` (optional): `[{"id": "crowd", "type": "poly" | "line", "pts": [[lon, lat], ...], "label": "..."}`, or
  `{"id": "fort", "type": "circle", "ll": [lon, lat], "r_km": 0.2}]`, shown by an event's `"show": ["crowd"]` and
  highlighted by `"focus"`.

### Base maps

`maps.json` holds this book's maps: `python3 -I addmap.py <id> <west> <south> <east> <north> "what it is for"`
adds one. `basemap.py` then draws it from Natural Earth (and OpenStreetMap rivers for maps under 250 km across)
with your labels:

```json
[{"t": "North Sea", "lon": 3.5, "lat": 56.0, "cls": "sea", "show": [300, 5000]},
 {"t": "Thames", "lon": 0.4, "lat": 51.5, "cls": "river", "show": [0, 400], "rot": -10}]
```

`cls` is sea, water, river, region, land or town; `show` = the camera widths (km) at which the label is drawn.
Label seas, regions and big rivers only (5-12): the scenes put on the places that matter.
There are no streets: a town plan would have to be drawn by hand, or shown as a picture instead.

## kind "list", "table", "timeline" (boards)

A small panel whose rows appear as they are read.

```json
{"kind": "list", "id": "thirteen-virtues", "title": "The 13 virtues", "start": {...}, "end": {...},
 "preview": true,
 "items": [{"id": "temperance", "label": "Temperance", "note": "Eat not to dullness; drink not to elevation.",
            "icon": "drink", "value": ""}],
 "events": [{"p": 62, "o": "...", "m": "...", "show": ["temperance"], "focus": "temperance",
             "cap": "1. Temperance: don't eat or drink too much."}]}
```

- `show`: item ids that appear from this event on. `focus`: the item highlighted now (shown too).
- `preview: true`: all labels are there from the start, faint, and fill in as they are read (good when the count
  matters); otherwise items appear one by one.
- **list** items: `label` at most 40 characters, `note` at most 110, `value` at most 16 (right-aligned: "£15").
- **table**: `"columns": ["What", "Pay", "Notes"]` (2-5) and `"rows": [{"id": "wagon", "cells": ["Wagon and
  driver", "15s a day", ""]}]`; cells at most 30 characters; `"total": true` draws a row as a sum line.
- **timeline** items also have `t`, the year (a number; 1736.5 for mid-year). Only dates the text gives or that
  are solidly sourced; otherwise "c." in the label. Put the person's age in the label or note where it helps.
- A board's event can switch the panel to a picture with `"pic": "<id>"` (then `show` / `hide` act on the
  picture's layers) and back with `"pic": ""`. End with `"pic": ""` if the next scene is a board.

## kind "picture"

```json
{"kind": "picture", "id": "keimers-printing-house", "title": "Keimer's printing house, 1723", "pic": "a1-press",
 "start": {...}, "end": {...},
 "events": [{"p": 24, "o": "...", "m": "...", "show": ["labels"], "cap": "..."}]}
```

No `map`, `places`, `route`, `at`, `cam` or `icon`: events only `show` and `hide` the picture's layers.

### The picture files (scenes)

`pics/<id>.svg`, where `id` starts with your file's prefix (`a1-press`), so two writers never collide.

- A standalone SVG, `viewBox="0 0 400 240"`, its own background (it must work on light and dark pages), at most
  40 KB. No scripts, no `on...=` handlers, no links, no `<image>`, no outside files or fonts. `merge.py` refuses
  anything else.
- Every id, class and `@keyframes` name inside starts with the picture id (the SVG is put into the page, so names
  must not collide).
- Movement (waves, smoke, a bobbing boat) as CSS `@keyframes` in its `<style>`, all inside
  `@media (prefers-reduced-motion: no-preference)`.
- Layers: elements with `data-layer="name"`. The layers named in a first-line comment `<!-- later: people spray -->`
  start hidden; an event's `"show": ["people"]` fades them in, `"hide": [...]` fades them out.
- On a phone the picture is about 290-330 px wide, so: label `font-size` at least 18, strokes at least 1.5,
  `font-family="Georgia, serif"`, dark text with a light halo (`paint-order="stroke" stroke="#fff"
  stroke-width="3"`), at most about 6 labels of one or two words.
- An explainer of a thing or a size has something for scale: a person about 1.7 m tall beside it.
- Say what is not known: "roughly", "boats like this were about 9-12 m", and a `<!-- src: ... -->` comment.
- Look at it before you use it: `../.venv/bin/python -I preview.py pics/a1-press.svg maps-work/a1.png 300 180
  labels,people` renders it as the reader does, with those layers on.

## Name cards

`names/people.json`, the who's who:

```json
{"people": {
  "josiah-franklin": {"name": "Josiah Franklin",
                      "about": "Franklin's father, a Boston tallow-chandler and soap-boiler.",
                      "aka": ["Josiah", "Josiah Franklin"], "pages": [9, 10, 11, 13],
                      "refs": [["Peter Folger", "peter-folger"]]}}}
```

- `about`: one or two plain sentences; who they are to this book, as of the pages they are on.
- `aka`: every way the text writes the name. `pages`: where they are named (leave it out to mean every page).
  Two people who share a name form must not share pages for it.
- `refs` (optional): words of the `about` that open another person's card.

`names.py draft` turns this into `names/mentions.json`, one list per page and version, each entry
`[name as written, person id, n]` = the n-th time that name is written on the page. You can edit it by hand (take a
tag out, change an id); `names.py check` says whether every tag still lands.

## Extra cards

`cards/cards.json`:

```json
{"cards": {
  "hasty-pudding": {"name": "Hasty pudding", "kind": "food",
                    "about": "Cornmeal or oatmeal boiled in water or milk to a thick porridge.",
                    "facts": [["Like today", "porridge or polenta"], ["Cost", "about a penny a bowl"]],
                    "links": [{"t": "Where this comes from", "u": "https://...", "k": "text"}],
                    "src": "how we know", "pic": "hasty-pudding.svg"},
  "pilgrims-progress": {"name": "The Pilgrim's Progress", "kind": "book", "about": "...",
                        "read": {"url": "https://www.gutenberg.org/cache/epub/131/pg131.txt",
                                 "find": "As I walked through the wilderness", "licence": "Public domain"}}},
 "o": {"16": [["hasty pudding", "hasty-pudding"]]},
 "m": {"16": [["hasty pudding", "hasty-pudding"]]}}
```

- `kind`: food, money, custom, place, thing, book, poem, pamphlet, scripture or periodical.
- `about`: a few sentences (the card shows about 230 characters; "More" opens the rest). `facts`: `[label,
  value]` pairs, the first three on the card. `links`: https only. `src`: how we know.
- `pic` (optional): a file in `cards/pics/`, best at `viewBox="0 0 240 160"`, the same safety rules as scene
  pictures, at most 60 KB.
- `read` (optional, for works): a plain-text (`.txt`) copy, https only, at most 15 MB; `cards.py install`
  downloads it and "Read it" opens it at the line where `find` starts.
- `o` / `m`: per page, `[phrase as written, card id]`. The phrase becomes tappable; it is found after the name
  cards are put in, so a phrase with a name inside it may be shown in part.
