#!/usr/bin/env python3
"""
Entry point for the pwctl server.

Usage:
    python run.py           # Start server on port 8001
    python run.py --port 8080  # Custom port

The --headed flag is passed via the /session/start endpoint, not here.
"""

import argparse
import uvicorn


def main():
    parser = argparse.ArgumentParser(description="Start the pwctl server")
    parser.add_argument("--port", type=int, default=8001, help="Port to run the server on")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Host to bind to")
    parser.add_argument("--reload", action="store_true", help="Enable auto-reload for development")
    args = parser.parse_args()

    print(f"Starting pwctl server on http://{args.host}:{args.port}")
    print("Use POST /session/start with {\"headed\": true} to start a visible browser")

    uvicorn.run(
        "api:app",
        host=args.host,
        port=args.port,
        reload=args.reload
    )


if __name__ == "__main__":
    main()
