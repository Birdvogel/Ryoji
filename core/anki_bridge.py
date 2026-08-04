#!/usr/bin/env python3
"""Bridge for inserting notes into Anki via the AnkiConnect add-on.

This talks to a locally running Anki instance (with the AnkiConnect add-on
installed) over its HTTP JSON API, by default at http://127.0.0.1:8765.
It uses only the Python standard library, so no `pip install` is required.

Typical use::

    # sanity check that Anki + AnkiConnect are reachable
    python core/anki_bridge.py ping

    # add a single note (deck is created if missing)
    python core/anki_bridge.py add \
        --deck "German::Vocab" --model Basic \
        --front "..." --back "..." --tag german --tag nagen

    # add many notes from a JSON file: [{"front": "...", "back": "...",
    #                                    "tags": ["..."]}, ...]
    python core/anki_bridge.py add-batch --file cards.json \
        --deck "German::Vocab" --model Basic --tag german

Exit codes:
    0  success
    1  usage / input error
    2  could not reach Anki (AnkiConnect not running / not reachable)
    3  AnkiConnect returned an error for the requested action
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

DEFAULT_URL = "http://127.0.0.1:8765"
ANKICONNECT_VERSION = 6

# Exit codes (also documented in the module docstring).
EXIT_OK = 0
EXIT_USAGE = 1
EXIT_UNREACHABLE = 2
EXIT_ANKI_ERROR = 3


class AnkiUnreachable(Exception):
    """Raised when the AnkiConnect endpoint cannot be reached at all."""


class AnkiError(Exception):
    """Raised when AnkiConnect accepts the request but reports an error."""


def invoke(action, url=DEFAULT_URL, timeout=10.0, **params):
    """Call a single AnkiConnect action and return its `result`.

    Raises AnkiUnreachable if the endpoint is down/unreachable, and
    AnkiError if AnkiConnect returns a non-null `error` field.
    """
    payload = json.dumps(
        {"action": action, "version": ANKICONNECT_VERSION, "params": params}
    ).encode("utf-8")
    request = urllib.request.Request(
        url, data=payload, headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        # Connection refused, DNS failure, timeout, etc.
        raise AnkiUnreachable(
            f"could not reach AnkiConnect at {url}: {exc.reason}"
        ) from exc
    except (ValueError, urllib.error.HTTPError) as exc:
        raise AnkiError(f"invalid response from AnkiConnect: {exc}") from exc

    # AnkiConnect always returns an object with exactly `result` and `error`.
    if not isinstance(body, dict) or "error" not in body or "result" not in body:
        raise AnkiError(f"unexpected response shape from AnkiConnect: {body!r}")
    if body["error"] is not None:
        raise AnkiError(str(body["error"]))
    return body["result"]


def ensure_deck(name, url=DEFAULT_URL):
    """Create the deck if it does not already exist (idempotent)."""
    invoke("createDeck", url=url, deck=name)


def add_note(front, back, deck, model, tags, url=DEFAULT_URL, allow_duplicate=False):
    """Add one note and return its note id."""
    note = {
        "deckName": deck,
        "modelName": model,
        "fields": {"Front": front, "Back": back},
        "tags": list(tags),
        "options": {
            "allowDuplicate": allow_duplicate,
            "duplicateScope": "deck",
        },
    }
    return invoke("addNote", url=url, note=note)


def _print_unreachable_help(url):
    print(
        f"ERROR: {url} is not reachable.\n"
        "Anki must be running on this machine with the AnkiConnect add-on\n"
        "installed (add-on code 2055492159), listening on the port above.\n"
        "Note: a remote/cloud session cannot reach your local Anki — run this\n"
        "script on the same machine where Anki is running.",
        file=sys.stderr,
    )


def cmd_ping(args):
    version = invoke("version", url=args.url)
    print(f"OK: AnkiConnect reachable at {args.url} (API version {version})")
    return EXIT_OK


def cmd_decks(args):
    decks = invoke("deckNames", url=args.url)
    for name in sorted(decks):
        print(name)
    return EXIT_OK


def cmd_models(args):
    models = invoke("modelNames", url=args.url)
    for name in sorted(models):
        print(name)
    return EXIT_OK


def cmd_add(args):
    ensure_deck(args.deck, url=args.url)
    note_id = add_note(
        front=args.front,
        back=args.back,
        deck=args.deck,
        model=args.model,
        tags=args.tag,
        url=args.url,
        allow_duplicate=args.allow_duplicate,
    )
    print(f"OK: added 1 note (id={note_id}) to deck '{args.deck}'")
    return EXIT_OK


def cmd_add_batch(args):
    try:
        with open(args.file, encoding="utf-8") as handle:
            cards = json.load(handle)
    except OSError as exc:
        print(f"ERROR: cannot read {args.file}: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except ValueError as exc:
        print(f"ERROR: {args.file} is not valid JSON: {exc}", file=sys.stderr)
        return EXIT_USAGE

    if not isinstance(cards, list) or not cards:
        print(
            f"ERROR: {args.file} must contain a non-empty JSON array of cards",
            file=sys.stderr,
        )
        return EXIT_USAGE

    ensure_deck(args.deck, url=args.url)
    added = 0
    for index, card in enumerate(cards):
        if not isinstance(card, dict) or "front" not in card or "back" not in card:
            print(
                f"ERROR: card #{index} must be an object with 'front' and 'back'",
                file=sys.stderr,
            )
            return EXIT_USAGE
        tags = list(args.tag) + list(card.get("tags", []))
        note_id = add_note(
            front=card["front"],
            back=card["back"],
            deck=args.deck,
            model=args.model,
            tags=tags,
            url=args.url,
            allow_duplicate=args.allow_duplicate,
        )
        added += 1
        print(f"  + note id={note_id}: {card['front'][:40]!r}")
    print(f"OK: added {added} note(s) to deck '{args.deck}'")
    return EXIT_OK


def build_parser():
    parser = argparse.ArgumentParser(
        prog="anki_bridge.py",
        description="Insert notes directly into Anki via AnkiConnect.",
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_URL,
        help=f"AnkiConnect endpoint (default: {DEFAULT_URL})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_ping = sub.add_parser("ping", help="check that Anki + AnkiConnect are reachable")
    p_ping.set_defaults(func=cmd_ping)

    p_decks = sub.add_parser("decks", help="list existing deck names")
    p_decks.set_defaults(func=cmd_decks)

    p_models = sub.add_parser("models", help="list existing note type (model) names")
    p_models.set_defaults(func=cmd_models)

    p_add = sub.add_parser("add", help="add a single note")
    p_add.add_argument("--deck", required=True, help="target deck (created if missing)")
    p_add.add_argument("--model", default="Basic", help="note type (default: Basic)")
    p_add.add_argument("--front", required=True, help="Front field content")
    p_add.add_argument("--back", required=True, help="Back field content")
    p_add.add_argument(
        "--tag", action="append", default=[], help="tag (repeatable)"
    )
    p_add.add_argument(
        "--allow-duplicate",
        action="store_true",
        help="add even if a duplicate exists in the deck",
    )
    p_add.set_defaults(func=cmd_add)

    p_batch = sub.add_parser("add-batch", help="add many notes from a JSON file")
    p_batch.add_argument("--file", required=True, help="JSON array of card objects")
    p_batch.add_argument("--deck", required=True, help="target deck (created if missing)")
    p_batch.add_argument("--model", default="Basic", help="note type (default: Basic)")
    p_batch.add_argument(
        "--tag", action="append", default=[], help="tag applied to every note (repeatable)"
    )
    p_batch.add_argument(
        "--allow-duplicate",
        action="store_true",
        help="add even if a duplicate exists in the deck",
    )
    p_batch.set_defaults(func=cmd_add_batch)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except AnkiUnreachable:
        _print_unreachable_help(args.url)
        return EXIT_UNREACHABLE
    except AnkiError as exc:
        print(f"ERROR: AnkiConnect: {exc}", file=sys.stderr)
        return EXIT_ANKI_ERROR


if __name__ == "__main__":
    sys.exit(main())
