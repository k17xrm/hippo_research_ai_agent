"""Research Hippo v0.1.0 entry point."""

import argparse
from pathlib import Path


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Research Hippo AI Research Assistant")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--cli", action="store_true", help="run the Rich CLI")
    mode.add_argument("--tui", action="store_true", help="run the Textual TUI (default)")
    mode.add_argument("--analyze", type=Path, nargs="+", metavar="PDF", help="analyze local papers")
    parser.add_argument("--question", default="", help="research question for --analyze")
    parser.add_argument("--paper-pdf", action="append", default=[], metavar="ID=PDF",
                        help="attach a local PDF to a live Search result")
    parser.add_argument("--mock", action="store_true", help="use deterministic demo data without an API")
    # Accept older launch commands; live sessions always run Planner then Search.
    parser.add_argument("--search", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--output", type=Path, help="save the CLI session as a new JSON file")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.search and args.mock:
        parser.error("--search uses real paper APIs and cannot be combined with --mock")
    if args.output and not (args.cli or args.analyze):
        parser.error("--output is supported with --cli or --analyze")
    if args.question and not args.analyze:
        parser.error("--question is supported with --analyze")
    if args.paper_pdf and (args.analyze or args.mock):
        parser.error("--paper-pdf requires live CLI or TUI search")
    if args.analyze:
        if args.mock or args.search:
            parser.error("--analyze uses local PDFs and a configured Ollama model")
        from ui.cli import start_analysis

        return start_analysis(args.analyze, args.question, args.output)
    papers = {}
    for entry in args.paper_pdf:
        identifier, separator, path = entry.partition("=")
        normalized = identifier.strip().casefold()
        if not separator or not normalized or not path.strip() or normalized in papers:
            parser.error("provide a unique --paper-pdf ID=PDF for each paper")
        papers[normalized] = Path(path)
    attachments = {"paper_pdfs": papers} if papers else {}
    if args.cli:
        from ui.cli import start_cli

        return start_cli(mock=args.mock, output_path=args.output, **attachments)

    from ui.tui.app import start_tui

    start_tui(mock=args.mock, **attachments)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
