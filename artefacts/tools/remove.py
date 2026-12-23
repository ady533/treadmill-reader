"""Take a book's artefacts out of the reader:
  python3 -I ~/treadmill/artefacts/tools/remove.py <book-id> [scenes] [names] [cards]     (none named: all three)
scenes = the moving maps, boards and pictures (.treadmill/scenes/<book>.json and .treadmill/scenes/<book>/);
names = the name cards (.treadmill/people/<book>.json); cards = the extra cards and their texts
(.treadmill/extras/<book>.json, extras/<book>/, works/<book>/). The reader stops showing them at once.
Your work folder (artefacts-work/<book>) is left as it is: delete it yourself if you want it gone too."""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import paths  # noqa: E402

WHAT = {"scenes": ["scenes/{b}.json", "scenes/{b}"], "names": ["people/{b}.json"],
        "cards": ["extras/{b}.json", "extras/{b}", "works/{b}"]}


def main():
    a = sys.argv[1:]
    if not a or not paths.BOOK_ID.fullmatch(a[0]) or any(x not in WHAT for x in a[1:]):
        sys.exit(__doc__)
    book, kinds = a[0], a[1:] or list(WHAT)
    gone = []
    for k in kinds:
        for rel in WHAT[k]:
            p = os.path.join(paths.STATE, rel.format(b=book))
            if os.path.islink(p) or os.path.isfile(p):
                os.remove(p)
                gone.append(p)
            elif os.path.isdir(p):
                shutil.rmtree(p)
                gone.append(p)
    print("removed:\n  " + "\n  ".join(gone) if gone else "nothing of %s was installed" % ", ".join(kinds))


if __name__ == "__main__":
    main()
