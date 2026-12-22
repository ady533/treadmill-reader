# Works referred to in Franklin's Autobiography

These are the books, poems, pamphlets, papers and Bible passages that Franklin mentions in the treadmill reader's
edition of the Autobiography (pages 8-129). Each mention is tied to a spot on the page so the reader can link to it.
Wherever a free public-domain text exists, it has been downloaded.

- **135 works** are listed. **76** have downloaded text. The other 59 are lost, never written, official records,
  quoted in full in the book itself, or have no free text (see Gaps below).
- **237 mentions** are anchored, each with a phrase from the modern page (`m`) and from the original page (`o`).
- **39 mentions** point at a particular passage and carry a **locator**: a file, a line and a search string, so a
  link can jump straight to the quoted lines.
- The folder is 86 MB, and every file is under 10 MB. It holds text and EPUB only: no scans or images.

## Files

- `manifest.json` is a JSON **list of works**, sorted by the page of first mention. Each work has these fields:
  - `id`: lower-case-dashes, the same as its folder name. One exception: `franklin-letters-to-shirley` uses the
    files of `franklin-political-pieces-1779`, which prints the letters.
  - `author`, `title`, `year`, and `kind`, which is one of book, poem, pamphlet, scripture or periodical.
  - `files`: a list of `{path, format, source_url, licence, edition, bytes}`. Paths are relative to this folder.
    Format is `txt`, `epub` or `tei-xml`. **The first file is the one to link to.**
  - `mentions`: a list of `{page, m, o, note, passage, confidence, reader_key, locate}`.
    - `m` and `o` are 3-8 words copied exactly from `text/pNNN.m.txt` and `pNNN.o.txt`. Each occurs once on its
      page, both by a plain text count and by the reader's own word matcher (`~/treadmill/scenes.py` and
      `words.py`, the same check the scenes' `check.py` uses). No two anchors on a page overlap.
    - `passage` describes the quoted or pointed-at text and where it is in the source. It is null when Franklin
      means the work as a whole.
    - `locate` (optional) is a list of `{file, line, search}`: `line` is 1-based in that `.txt` file, and `search`
      occurs exactly once in it. Where two editions are present, there is one entry per file.
    - `confidence` (high, medium or low) is how sure the identification is.
    - `reader_key` is the key the reading pass used.
  - Extra fields, beyond the brief:
    - `edition`: which edition was downloaded and whether Franklin could have known it.
    - `read_online`: the best link to read the work online.
    - `status`: why there is no file, or what kind of document it is.
    - `minor: true`: official records, business notices, Franklin's private papers, and texts quoted in full in
      the Autobiography. A link builder may want to skip these (43 works, 77 mentions).
- `<work-id>/` holds the downloaded files. Suffixes say where each came from:
  - `.pgNNN.txt` / `.pgNNN.epub`: Project Gutenberg plain text (UTF-8) and its "no images" EPUB.
  - `.tcp.xml`: the Text Creation Partnership TEI transcription (EEBO-TCP, ECCO-TCP or Evans-TCP). These are
    public domain and are fetched from github.com/textcreationpartnership.
  - The `.txt` beside a `.tcp.xml` is plain reading text made from it by `_build/tools/tei2txt.py`. Verse is one
    line per line, page breaks are `[page N]` and margin notes are `[Note: ...]`. The original spelling is kept,
    including the long s (ſ).
  - `.ia-ocr.txt`: uncorrected OCR text of an Internet Archive scan. It is usually an 18th-century edition and
    can be rough: ſ is often read as f, and lines are broken.
  - `.wikisource.txt`: page text from English Wikisource, with headers and notices stripped. The work is public
    domain; the transcription is under CC BY-SA.
- `_fetchlog.jsonl` has one line per download: URL, bytes, sha256 and time.
- `_build/` holds the means to redo all of this:
  - `mentions/` has the six readers' raw findings.
  - `tools/registry.py` is the curation: canonical works, editions, how reader keys map, and what was dropped.
  - `tools/notefix.py` corrects the readers' notes: details they gave from memory were either checked against
    the downloaded file (and the note now says what the file shows) or removed.
  - `tools/build.py` writes the manifest. `tools/validate.py` and `tools/checkphrases.py` check it.
  - `tools/fetch.py` and `tools/wsfetch.py` are the polite downloaders, `q*.tsv` are the download queues, and
    `tools/dropped.json` lists every dropped mention with its reason.

To rebuild and check:
`python3 -I -B _build/tools/build.py && python3 -I -B _build/tools/validate.py && python3 -I -B _build/tools/checkphrases.py manifest.json`

## How the mentions were found

Six readers each took a range of pages (8-24, 25-41, 42-58, 59-75, 76-100, 101-129). Each read every page in full,
in both the modern and the original text, rather than relying on a keyword search. They recorded every reference
to a written work: books he read, verse he quotes or echoes, pamphlets (his own and others'), newspapers, Bible
passages, laws and public papers.

That gave 302 raw mentions. Name greps were used afterwards only as a cross-check, along with a scan of the
original pages for verse-shaped blocks and Latin: every verse quotation (p11, 13, 17, 47, 63, 98) and the one
Latin quotation (Cicero, p63) maps to a mention. The raw mentions were merged
into canonical works in `registry.py`, and 65 were dropped, with the reason recorded in `_build/tools/dropped.json`.
They were dropped because they were:
- generic ("books of polemic divinity", "ancient histories");
- unidentifiable;
- proverbs with no source;
- echoes that Franklin does not actually refer to;
- private manuscripts;
- or, in one case, a reference that comes from the editor's endnote rather than from Franklin.

Quoted passages were then checked against the downloaded sources. These are the places where what Franklin says
differs from the source; each is recorded in the mention's note or the work's `edition`:

- **p17:** "Immodest words admit of no defence, / For want of modesty is want of sense" is not Pope's. It is from
  Roscommon's *Essay on Translated Verse*. The downloaded 1684 first edition reads "Immodest words (whatever the
  Pretence) / Always want Decency, and often, Sense". Franklin's wording is not in that file; it presumably comes
  from a later edition, which was not checked.
- **p46-47:** The motto "Whatever is, is right. Though purblind man..." mixes two poets. Dryden and Lee's *Oedipus*
  (1679) reads "What ever is, is in it's causes just". "Whatever is, is right" is from Pope's *Essay on Man*
  (1733), published years after the 1725 pamphlet. The 1725 *Dissertation* itself prints the Dryden version as its
  motto; its locator is included.
- **p63, Thomson's "Father of light and life":** the lines are not in the downloaded 1735 *Seasons*, so they
  entered "Winter" in a later revision (which one was not checked). They are located in the 1788 edition, which
  reads "feed my soul" where Franklin has "fill my soul".
- **p69:** The "empty sack" proverb is located in *The Way to Wealth* ("It is hard for an empty bag to stand
  upright"). Which almanac year first printed it was not checked.
- **p59:** The proverb reads, in Ray (1678), "A man must ask his wife leave to thrive".
- **p99:** Sancho's "government of blacks" is located in Motteux's translation at "I may transport my black slaves,
  make my profit of them" (ch. XX of the Gutenberg edition). Other translations were not compared.

## Editions

The first choice was Project Gutenberg. For works Franklin read as a young man, a contemporary edition from the
Text Creation Partnership was added or used instead, often an edition he could have used or one he printed:
- *Bonifacius*, 1710;
- Sewel's *History of the Quakers*, in Keimer's 1728 printing (imprint "Printed and Sold by SAMUEL KEIMER"), of
  which Franklin and Meredith printed forty sheets (p49);
- Whitefield's *Sermons*, in Franklin's own 1740 printing, and his *Journals* in seven American printings, four
  of them with Franklin's imprint and three Boston reprints (the first file is the first journal);
- Franklin's own pamphlets (*Modest Enquiry*, *Plain Truth*, *Fire-Places*, *Proposals*, the Carlisle treaty,
  the Hospital account);
- Cotton's *Scarronides*, Book I (1664) and Book IV (1665);
- early editions of Pope (*Essay on Criticism* 1711, *Essay on Man* 1734, *Dunciad Variorum* 1735), Dryden and
  Lee's *Oedipus* (1679), Roscommon (1684), Addison's *Cato* (1713) and Dryden's Juvenal (1693).

Works found in neither source came from Internet Archive OCR of old printed editions (mostly 18th-century;
Sturmy 1669, Seller 1680, the *Magnalia* 1820):
- Seller, Sturmy and Greenwood;
- Shaftesbury and Collins;
- Wollaston, Lyons and Young. The Wollaston is Palmer's "Re-printed in the Year 1724" second edition, the one
  Franklin names; since he reached London only on 24 December 1724, he may have set the 1725 Palmer printing
  instead (on the Internet Archive, not downloaded because its OCR is poorer);
- Thévenot, Foster and the Magnalia;
- the 1759 *Historical Review* and the 1779 *Political Pieces*;
- Dalibard, Nollet and Priestley.

Every TCP file carries a CC0 public-domain dedication in its TEI header. That includes the four the TCP catalogue
marks "Restricted" (Scarronides Book IV and the three Burton chapbooks); their headers say CC0 too.

A few came from Wikisource: the *Dissertation on Liberty and Necessity*, the Silence Dogood letters, the Albany
Plan and the 1701 Charter of Privileges. Each work's `edition` field says what was taken.

## Gaps

- **Lost or never written:**
  - Franklin's ballads *The Light House Tragedy* and the Blackbeard song (p14).
  - Dr. Brown's Bible travesty (p21).
  - Keimer's elegy on Aquila Rose (p24): printed in 1723, but no free text was found. It is not in Rose's
    *Poems*.
  - The friends' Psalm 18 paraphrases (p31-32).
  - *The Art of Virtue* (p65-66).
  - The Plan of Conduct (p42), which survives only in part.
  - The subordinate-clubs proposal, the city-watch paper and the 1743 academy draft.
  - Andrews's and Hemphill's sermons.
  - The Dunkers' creed, never printed by their own choice.
  - The answer to Nollet, begun and never finished.
- **Exist, but not downloaded** (most are in the *Papers of Benjamin Franklin*; `read_online` is a Founders Online
  search link):
  - The Busy-Body essays; *Articles of Belief*.
  - The Hemphill pamphlets of 1735 (only Dickinson's reply to one of them was downloaded).
  - *Protection of Towns from Fire*; *A Dialogue between X, Y, and Z*.
  - The Gazette essays (*A Man of Sense*, *Self-Denial*, the Hospital appeal); *Reasons and Motives*.
  - The *Heads of Complaint*; the Militia Act; the Junto rules.
  - The Founders Online links could not be checked by script, because the site refuses automated requests. Open
    them in a browser.
- **Newspapers and serials with no free full run:**
  - *New-England Courant* (only Nos. 179-255 are scanned on the Internet Archive; linked);
  - *Boston News-Letter*;
  - *American Weekly Mercury*;
  - *Pennsylvania Gazette*;
  - *Gentleman's Magazine* and *Philosophical Transactions* (linked, not downloaded);
  - the Pennsylvania Assembly's *Votes* and *Laws*. These are marked `minor`; the bills and acts named on
    p107-128 are folded into them.
- **Representative choices, where Franklin names no title:**
  - Burton's *Historical Collections* (3 of the 40-50 chapbooks);
  - Bunyan's "works in separate little volumes" (3 titles);
  - Tryon (*The Way to Health*);
  - Shaftesbury (*Characteristicks*);
  - Collins (*Discourse of Free-Thinking*);
  - Young's satires (*Love of Fame*; the edition's endnote suggests the *Epistles to Mr. Pope* instead);
  - the Boyle Lectures (nothing downloaded);
  - Colden for "a former defeat" (p104, low confidence; located at Denonville's 1687 march with "fifteen hundred
    French", but whether Franklin read it there is not known);
  - Priestley for "the histories of electricity".
- **Edition compromises:**
  - The *Magnalia* is only volume 2 of the 1820 reprint, but it holds the Folger passage. It is the Allen County
    scan, whose OCR is much cleaner than the Princeton scan used at first.
  - Greenwood's grammar is the 1722 second edition rather than the 1711 first, because its OCR is less garbled.
  - *Religious Courtship* is the 1793 Philadelphia edition.
  - The Spectator is Morley's complete edition, not the original third volume alone; the locator jumps to
    No. 170.
  - Folger's poem is the 1763 printing.
  - The Pilgrim's Progress in Dutch (p20) is not included.
  - The Latin New Testament (p72) is of unknown edition and was not downloaded.
- **Not in this edition:** the letters of Abel James and Benjamin Vaughan, which the edition omits after the
  memo on p56. They are taken from Project Gutenberg #148, which has them, and a locator jumps there.
- **Not covered:** the editor's endnotes (p130-137, which exist only as `.o` files) were outside the brief's
  pages 8-129 and were not searched for mentions of their own. They were used only to check claims, such as the
  Oedipus line and Pope's note on Ralph. They cite a few works of their own, such as Pope's *Epilogue to the
  Satires* on Foster and Irving's *Sketch Book*.
- **OCR quality** (`.ia-ocr.txt`; a crude share-of-clean-words score, all checked by eye too): most files read
  acceptably (Magnalia, Lyons, Wollaston, Foster, Collins, Shaftesbury, Priestley, the 1759 and 1779 Franklin
  volumes, Thevenot, Young), and the French ones (Dalibard, both Nollets, Moreau) are readable with accent errors.
  Rough: Ralph's poems (some garbled pages), Greenwood and Sturmy. Seller is mostly numerical tables, which the
  OCR garbles; its prose is readable.
- **Links not checked by script:** the Royal Society archive link for the *Philosophical Transactions* refuses
  scripted requests (HTTP 403); open it in a browser.
- **Pitfalls for the link builder:**
  - The reader puts endnote numbers inside the text it matches against, so a phrase that crosses a note marker
    fails. The phrases here avoid them (e.g. p16 "concurrence you desire. Pope", p62 "in his Golden Verses").
  - Several pages put a no-break space after "Mr.", "Dr." and "St."; the phrases contain it where needed.
