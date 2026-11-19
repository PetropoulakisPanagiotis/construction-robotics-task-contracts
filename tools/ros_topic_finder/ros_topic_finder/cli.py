"""Terminal interface to the same ROS topic discovery and ranking service."""

import argparse
import json
import sys

from .app import TopicService, serve


def make_parser():
    parser = argparse.ArgumentParser(
        prog="ros-topic-finder", description="Read-only ROS 2 topic/message-field explorer"
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    for name in ("scan", "search", "serve"):
        sub = subcommands.add_parser(name)
        sub.add_argument("--fixture", help="Offline test catalog JSON (NOT a live ROS graph)")
        sub.add_argument("--hidden", action="store_true", help="Include hidden ROS topics")
        sub.add_argument("--timeout", type=float, default=12.0)
        if name == "scan":
            sub.add_argument("--json", action="store_true", help="Print full catalog JSON")
        if name == "search":
            sub.add_argument("query", help="Natural language, e.g. 'odometry velocity'")
            sub.add_argument("--engine", choices=("keyword", "llm"), default="keyword")
            sub.add_argument("--device", choices=("cpu", "gpu"), default="cpu")
            sub.add_argument("--model", choices=("small", "better"), default="small")
            sub.add_argument("--limit", type=int, default=40)
            sub.add_argument("--json", action="store_true")
        if name == "serve":
            sub.add_argument("--port", type=int, default=8765)
    return parser


def main(argv=None):
    args = make_parser().parse_args(argv)
    if not 0 < args.timeout <= 120:
        print("--timeout must be between 0 and 120 seconds", file=sys.stderr)
        return 2
    service = TopicService(fixture=args.fixture, hidden=args.hidden, timeout=args.timeout)
    try:
        if args.command == "serve":
            serve(service, port=args.port)
            return 0
        info = service.scan()
        if args.command == "scan":
            if args.json:
                print(json.dumps(service.catalog, indent=2))
            else:
                print(f"Topics: {info['topic_count']} | unresolved types: {info['unresolved_count']} | source: {info['source']}")
                for topic in service.catalog["topics"]:
                    print(f"  {topic['name']}: {', '.join(m['type'] for m in topic['messages'])}")
            return 0
        result = service.search(args.query, args.engine, args.device, args.model, args.limit)
        if args.json:
            print(json.dumps(result, indent=2))
            return 0
        print(f"Total topics: {result['topic_count']} | Filtered topics: {result['filtered_count']}")
        print(f"Intent tags: {', '.join(result['intents']) or '(none)'} | Engine: {result['engine']}")
        for record in result["results"]:
            print(f"\n{record['name']}  [score {record['score']:.1f}]")
            for message in record["messages"]:
                state = "" if message["resolved"] else " (definition unavailable)"
                print(f"  {message['type']}{state}")
            for field in record["matched_fields"][:8]:
                print(f"    {field['path']}: {field['type']}")
        return 0
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
