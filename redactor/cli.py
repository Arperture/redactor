"""Command-line interface: ``redactor [options] INPUT ...``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .config import CustomPattern, RedactionConfig
from .detectors import REGISTRY, all_categories, default_categories


def _parse_color(value: str) -> tuple[int, int, int]:
    v = value.strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    if len(v) != 6:
        raise argparse.ArgumentTypeError(f"invalid color '{value}' (use e.g. #000000)")
    try:
        return tuple(int(v[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid color '{value}'") from exc


def _parse_pattern(value: str) -> CustomPattern:
    if "=" not in value:
        raise argparse.ArgumentTypeError("pattern must be NAME=REGEX")
    name, regex = value.split("=", 1)
    name = name.strip()
    if not name or not regex:
        raise argparse.ArgumentTypeError("pattern must be NAME=REGEX")
    return CustomPattern(name=name, pattern=regex)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="redactor",
        description="Offline PI redaction for PDFs, images, Word docs, text and zips.",
    )
    p.add_argument("inputs", nargs="*", type=Path, help="files, folders and/or .zip archives")
    p.add_argument("-o", "--output-dir", type=Path, default=None,
                   help="where to write redacted copies (default: next to each input)")

    g = p.add_argument_group("what to redact")
    g.add_argument("--types", default=None,
                   help="comma-separated categories (default: %s)" % ",".join(default_categories()))
    g.add_argument("--all-types", action="store_true", help="enable every category")
    g.add_argument("--list-types", action="store_true", help="list categories and exit")
    g.add_argument("--pattern", action="append", type=_parse_pattern, default=[],
                   metavar="NAME=REGEX", help="add a custom regex (repeatable)")
    g.add_argument("--hide", action="append", default=[], metavar="WORDS",
                   help="always hide this name or phrase (repeatable)")
    g.add_argument("--no-keep-last4", dest="keep_last4", action="store_false",
                   help="redact the full value instead of keeping the last 4 digits")
    g.add_argument("--aggressive-accounts", action="store_true",
                   help="flag long digit runs as account numbers without a nearby keyword")
    g.add_argument("--no-nlp", dest="use_nlp", action="store_false",
                   help="for the 'name' category, skip spaCy NER and use regex heuristics only")

    s = p.add_argument_group("style")
    s.add_argument("--mode", choices=["box", "blur"], default="box",
                   help="solid box (default, irreversible) or blur/pixelate (images only)")
    s.add_argument("--color", type=_parse_color, default=(0, 0, 0),
                   metavar="#RRGGBB", help="box fill color (default: black)")
    s.add_argument("--blocks", type=int, default=12, help="mosaic tile size for blur mode")

    o = p.add_argument_group("ocr (images / scanned pdfs)")
    o.add_argument("--ocr", choices=["auto", "always", "never"], default="auto",
                   help="auto: OCR only image-only pages; always: OCR everything; never: text only")
    o.add_argument("--ocr-lang", default="eng", help="Tesseract language (default: eng)")

    p.add_argument("--no-strip-metadata", dest="strip_metadata", action="store_false",
                   help="keep document metadata (author/title/...) in outputs")
    p.add_argument("--suffix", default="_redacted", help="output filename suffix")
    p.add_argument("-q", "--quiet", action="store_true", help="only print the final summary")
    p.add_argument("--version", action="version", version=f"redactor {__version__}")
    return p


def _resolve_categories(args) -> list[str]:
    if args.all_types:
        return all_categories()
    if args.types:
        requested = [t.strip() for t in args.types.split(",") if t.strip()]
        unknown = [t for t in requested if t not in REGISTRY]
        if unknown:
            raise SystemExit(f"unknown categories: {', '.join(unknown)}")
        return requested
    return default_categories()


def config_from_args(args) -> RedactionConfig:
    return RedactionConfig(
        categories=_resolve_categories(args),
        keep_last4=args.keep_last4,
        aggressive_accounts=args.aggressive_accounts,
        use_nlp=args.use_nlp,
        mode=args.mode,
        box_color=tuple(args.color),
        pixelate_blocks=args.blocks,
        ocr_mode=args.ocr,
        ocr_lang=args.ocr_lang,
        custom_patterns=list(args.pattern),
        words=list(args.hide),
        strip_metadata=args.strip_metadata,
        suffix=args.suffix,
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_types:
        print("Available categories (✓ = on by default):")
        for name in all_categories():
            spec = REGISTRY[name]
            mark = "✓" if spec.default_on else " "
            print(f"  [{mark}] {name:15s} {spec.description}")
        from .nlp import spacy_available, spacy_reason_unavailable
        if spacy_available():
            print("\nName NER: spaCy model available (full name detection enabled).")
        else:
            print(f"\nName NER: regex-only ({spacy_reason_unavailable()}).")
        return 0

    if not args.inputs:
        parser.error("no inputs given (files, folders or .zip archives)")

    config = config_from_args(args)
    bad = config.invalid_custom_patterns()
    if bad:
        print("error: invalid custom regex(es): " + ", ".join(b.name for b in bad), file=sys.stderr)
        return 2

    # Imported here so --list-types/--help work even without the heavy deps.
    from .pipeline import redact_inputs

    def progress(done: int, total: int, name: str) -> None:
        if not args.quiet:
            print(f"[{done}/{total}] {name}")

    report = redact_inputs(args.inputs, args.output_dir, config, progress=progress)
    print()
    print(report.text_summary())
    return 1 if report.had_errors else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
