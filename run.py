"""Launch script for Budgetly."""

from __future__ import annotations

import argparse
import threading
import webbrowser

from backend.server import create_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Budgetly local web app.")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="Port to listen on (default: 8765)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open browser automatically")
    args = parser.parse_args()

    server, db = create_server(host=args.host, port=args.port)
    url = f"http://{args.host}:{server.server_port}"
    print(f"Budgetly is running at {url}")
    print(f"Local database: {db.db_path}")
    print("Press Ctrl+C to stop.")

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down Budgetly...")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
