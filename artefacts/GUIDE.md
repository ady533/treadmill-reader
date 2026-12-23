# What to make, and how good it has to be

An artefact must take load off the reader. It has fewer words than the text, and it shows structure the text hides:
who, what, how much, when, where, how big. It is never a paraphrase of a paragraph in a box. Where the text is
already easy, make nothing: no artefact is better than a filler one.

## Read every page asking these questions

1. **Who against whom?** People in a contest, a deal or a rivalry: show them side by side, with their ages *at that
   moment*, their size or record, and who was favoured. If size matters, draw them to scale.
2. **When?** A story that spans years: a timeline, with the person's **age** on each item. Give ages even when the
   text only implies them (from a birth year given earlier).
3. **How many, how much?** Numbers in sentences: a table. A trend or a gap: a small chart picture. When the book
   says "the chart below" and the figure is missing, redraw it.
4. **Where?** Journeys, and places you can point at: a moving map. Not trivial walks across a room or a town.
5. **What does it look like, how big?** Objects, places, set-ups, a boat, a press, a stove: an explainer picture with
   a 1.7 m person for scale and a modern comparison ("about as long as a bus").
6. **How does it work?** A process, a model, a rule: a step picture that builds with the reading, or a running list.
7. **What happened in the room?** A vivid moment: a small animated vignette (spray over a boat, a crowd).
8. **Who is this?** Every person named: a name card (`names.py`).
9. **What is that?** Foods, money and prices, objects, customs, and the works the book quotes: an extra card
   (`cards.py`). For money, what it bought then (a week's wages, a loaf) and, only with a source, roughly what that
   is today.
10. **Again?** When the book comes back to an earlier story, re-show the same picture or board, not a new one.

Skip pure argument, moralising and reflection, unless a board truly makes them lighter to hold in mind.

## Quality rules

- Facts come from the text, or from a source you name (`src`), and the panel says "not in the text" where that
  matters. Guesses are marked as guesses ("roughly", `guess: true`). Look things up (places, dates, sizes) rather
  than trusting memory.
- Captions: at most 90 characters, present tense, plain words, one concrete thing each.
- Pictures are read on a phone at about 300 px wide: few, large labels; bold lines. Look at every one, in every layer
  state, at 400x240 and 300x180 (`preview.py`), and in the reader's dark theme too.
- Pick the format that takes the most load off: journeys a map; several named things a list; numbers or comparisons
  a table; dated events a timeline; a thing or a scene a modern reader can't picture a picture.
- One artefact at a time: scenes never overlap in the text.

## Working on a whole book

- Plan first: which pages deserve what, and which base maps they need (the `plan` job, or by hand). Build the base
  maps **before** writing map scenes, so writers can look at them.
- Work in chunks of about 8-15 pages, one file per chunk (`parts/a1.json`, `parts/a2.json`, ... each with its own
  picture prefix `a1-`, `a2-`), so several Claude sessions can work side by side without touching each other's
  files.
- Check each chunk with a second, independent pass (another Claude session, or yourself): every number against its
  source, every anchor on its page, every picture readable at 300 px, nothing that only paraphrases.
- Install each chunk as soon as it passes (`merge.py parts/a1.json`), then look at it in the reader.
- A board shows an empty panel until its first event, so put the first event close to the start.
