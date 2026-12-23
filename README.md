# Treadmill reader

A small, self-hosted e-reader for reading or listening while you walk on a treadmill, or anywhere else. Books are
split into short pages with big text. It also has bookmarks that follow you across devices, an audiobook mode with
the words lit up as they're said, name cards for the people in a book, and maps and pictures that come up as the
story moves.

It runs on your own server, with nothing but Python 3. Open it from a phone or laptop in a browser. It works on old
browsers too, which is the point: the treadmill's own browser is very old.

Two public-domain books come with it:

- **Benjamin Franklin, *Autobiography*.** A modern-English version sits beside the original. It also has name cards,
  moving maps, picture explainers, and the books Franklin mentions, which you can read in the app.
- **Shakespeare, *Macbeth*.** A modern-English line sits beside every line.

## Install

On a Linux machine with `python3`, `curl` and `tar`. No sudo, no pip:

```sh
curl -fsSL https://raw.githubusercontent.com/ady533/treadmill-reader/main/install.sh | bash
```

That installs into `~/treadmill` and starts it as a systemd *user* service on port 8777. Then open
`http://127.0.0.1:8777/` on that machine.

The audiobooks for the two books are an optional extra download (about 350 MB):

```sh
curl -fsSL https://raw.githubusercontent.com/ady533/treadmill-reader/main/install.sh | bash -s -- --audio
```

Options: `--dir DIR`, `--no-service` (start it yourself with `~/treadmill/treadmill local`) and `--no-tailscale`.
To update, run the same line again: your bookmarks, notes and the books you added are kept.

If you prefer to read an installer before running it:
`curl -fsSLO https://raw.githubusercontent.com/ady533/treadmill-reader/main/install.sh && less install.sh && bash install.sh`

## Opening it from your phone

It never listens on all interfaces. It listens on `127.0.0.1`, and on your Tailscale address if
[Tailscale](https://tailscale.com) is installed.

- **With Tailscale**, open `http://<this-server's-tailnet-name>:8777/` from any of your devices. Devices shared into
  your tailnet by other people are refused.
- **Without Tailscale**, use an SSH tunnel: run `ssh -L 8777:127.0.0.1:8777 you@server`, then open
  `http://127.0.0.1:8777/` on that computer.

To start at boot without logging in, run once: `sudo loginctl enable-linger $USER`. The installer tells you if this
is needed.

## Using it

- **Keys:** press `?` on a reading or Listen page to see a keyboard showing what each key does. In short:
  - **reading pages:** `←` `→` turn pages;
  - **Listen:** space or `k` play or pause, `j` and `l` go back or on 15 s, `s` and `d` make it slower or faster
    by 0.1×, and `r` switches between 1× and your fast speed.
- **On a phone:** tap a word on the Listen page to play from there. The − and + next to the speed change it by
  0.1×.
- **Add your own books:** run `~/treadmill/treadmill add book.epub`, or use the control panel at `/admin`. The
  control panel opens from the machine itself, or from your own Tailscale devices.
- **Commands:** `~/treadmill/treadmill status`, `restart` and `service stop` / `start`, or `~/treadmill/treadmill
  --help` for the whole list.

New books get pages, bookmarks and the reading tracker straight away. The maps, pictures, name cards and other
artefacts can be made for them too, with Claude Code: see [artefacts/README.md](artefacts/README.md). Audiobooks
for other books need a text-to-speech model that isn't included here, and making modern-English versions isn't
covered.

## Uninstall

```sh
~/treadmill/treadmill service uninstall
rm -rf ~/treadmill
```

See [NOTICE.md](NOTICE.md) for where the books, texts, maps and voices come from.
