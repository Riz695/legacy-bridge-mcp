"""Command line: ``legacy-bridge serve | seed | simulate | new-key | hash-key``."""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from legacy_bridge import __version__


def _serve(args: argparse.Namespace) -> None:
    from legacy_bridge.config import Settings
    from legacy_bridge.server import build_runtime

    settings = Settings.load()
    if args.role:
        settings.stdio_principal = type(settings.stdio_principal)(
            settings.stdio_principal.name, args.role
        )
    runtime = build_runtime(settings)
    try:
        if args.transport == "stdio":
            from legacy_bridge.transports.stdio import serve_stdio

            session = runtime.server.new_session(settings.stdio_principal, session_id="stdio")
            logging.getLogger("legacy_bridge").info(
                "stdio session as %s (%s)",
                settings.stdio_principal.name,
                settings.stdio_principal.role,
            )
            asyncio.run(serve_stdio(session))
        else:
            import uvicorn

            from legacy_bridge.security.auth import ApiKeyAuthenticator
            from legacy_bridge.transports.http import create_http_app

            if not settings.api_keys:
                sys.exit(
                    "HTTP transport needs API keys: set LB_CONFIG to a YAML file with api_keys."
                )
            app = create_http_app(
                runtime.server,
                ApiKeyAuthenticator(settings.api_keys),
                allowed_origins=settings.allowed_origins,
            )
            uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    finally:
        runtime.close()


def _seed(args: argparse.Namespace) -> None:
    from legacy_bridge.config import Settings
    from legacy_bridge.legacy_data import seed_erp, seed_payroll, seed_shipments

    settings = Settings.load()
    url = args.erp_url or settings.erp_url
    seed_erp(url)
    seed_payroll(settings.payroll_dir)
    seed_shipments(url, settings.shipments_path)
    print(f"Seeded ORION ERP ({url}), PAYROLL.DAT and ShipTrack data.")


def _simulate(args: argparse.Namespace) -> None:
    import uvicorn

    from legacy_bridge.config import Settings
    from legacy_bridge.simulators.shiptrack import create_app

    settings = Settings.load()
    app = create_app(
        settings.shipments_path,
        username=settings.shiptrack_user,
        password=settings.shiptrack_password,
    )
    uvicorn.run(app, host=args.host, port=args.port)


def _new_key(args: argparse.Namespace) -> None:
    from legacy_bridge.security.auth import generate_key, hash_key

    key = generate_key()
    print(f"key:    {key}\nsha256: {hash_key(key)}")


def _hash_key(args: argparse.Namespace) -> None:
    from legacy_bridge.security.auth import hash_key

    print(hash_key(args.key))


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(
        level=logging.INFO, stream=sys.stderr, format="%(levelname)s %(name)s: %(message)s"
    )
    parser = argparse.ArgumentParser(
        prog="legacy-bridge", description="MCP server for legacy systems"
    )
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command", required=True)

    serve = sub.add_parser("serve", help="run the MCP server")
    serve.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--role", help="role for the stdio session (overrides LB_ROLE)")
    serve.set_defaults(func=_serve)

    seed = sub.add_parser("seed", help="(re)generate the fake legacy data")
    seed.add_argument("--erp-url")
    seed.set_defaults(func=_seed)

    sim = sub.add_parser("simulate", help="run a legacy system simulator")
    sim.add_argument("system", choices=["shiptrack"])
    sim.add_argument("--host", default="127.0.0.1")
    sim.add_argument("--port", type=int, default=8081)
    sim.set_defaults(func=_simulate)

    sub.add_parser("new-key", help="generate an API key and its hash").set_defaults(func=_new_key)
    hk = sub.add_parser("hash-key", help="print the SHA-256 of an API key")
    hk.add_argument("key")
    hk.set_defaults(func=_hash_key)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
