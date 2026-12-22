# Where things come from

- **The two books** are the [Standard Ebooks](https://standardebooks.org) editions of Benjamin Franklin's
  *Autobiography* and Shakespeare's *Macbeth*. They are in the public domain, and Standard Ebooks dedicates its own
  work on them to the public domain (CC0).
- **The modern-English versions, name cards, extra cards, picture explainers and map scenes** were written for this
  reader with Claude.
- **The works Franklin mentions** (`data/works/`) are public-domain texts:
  - from [Project Gutenberg](https://www.gutenberg.org), with each file's Project Gutenberg licence kept inside it;
  - from the [Text Creation Partnership](https://textcreationpartnership.org) (EEBO/ECCO-TCP, public domain);
  - from scans at the [Internet Archive](https://archive.org).

  `data/works/franklin-autobiography/manifest.json` gives each file's source.
- **Maps** are drawn from [Natural Earth](https://www.naturalearthdata.com) (public domain). The rivers on the
  smallest maps are © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors (ODbL).
- **Audio** (the optional `audio` branch):
  - read by the [Kokoro](https://huggingface.co/hexgrad/Kokoro-82M) voice `af_heart` (Apache 2.0);
  - a few Franklin pages are read by the Piper voice "Jenny (Dioco)", trained on the
    [Jenny dataset by Dioco](https://github.com/dioco-group/jenny-tts-dataset);
  - word timings by Whisper (base.en).
