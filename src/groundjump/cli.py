"""Command line: run, setup, demo, bench, doctor, inspect, key, model, mic and voice-setup."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import logging
import sys
from pathlib import Path

from . import naming, secrets
from .config import PLACE, STRAY, Config, ConfigError, load
from .core.modes import MODES
from .models import choice as model_choice
from .models.base import ModelError
from .platform.base import Platform, PlatformError
from .voice.base import VoiceError
from .voice.microphones import listing, microphones, pick, remember, remembered


def main(argv: list[str] | None = None) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)  # type: ignore[union-attr]
    sys.stdin.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    logging.getLogger("comtypes").setLevel(logging.ERROR)
    args = _parser().parse_args(argv)
    try:
        return args.run(args)
    except (ConfigError, ModelError, PlatformError, VoiceError) as exc:
        print(f"Groundjump cannot continue: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


def _parser() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--model", help='"provider:model", for example ollama:gemma4 or claude:haiku')
    shared.add_argument("--base-url", help="address of an OpenAI-compatible server")
    shared.add_argument("--effort", help="how hard the model thinks, if it supports that")
    shared.add_argument("--pace", choices=["fast", "careful"], help="careful shows every step and pauses before it")
    shared.add_argument("--permissions", choices=list(MODES), default=argparse.SUPPRESS, help="ask: before every risky step. edits: one yes covers the edits in a document (the default). "
                        "auto: no question for those edits and for clicks it cannot read")  # fmt: skip
    shared.add_argument("--listen", choices=["open", "push", "off"], help="always listening (the default), push to talk, or no voice")
    shared.add_argument("--mic", help="microphone for this run: a number from 'groundjump mic', or part of its name")
    shared.add_argument("--no-overlay", action="store_true", help="show status only in the terminal")
    shared.add_argument("--config", type=Path, help="path to a settings file")
    shared.add_argument("--order", default="", help="carry out this one order, then leave")

    parser = argparse.ArgumentParser(prog="groundjump", description=__doc__, parents=[shared])
    parser.set_defaults(run=_run)
    commands = parser.add_subparsers(title="commands")
    setup = commands.add_parser("setup", help="choose the name, the model, the microphone and the speech model")
    setup.set_defaults(run=_setup)
    demo = commands.add_parser("demo", parents=[shared], help="open the test window and work only in that")
    demo.set_defaults(run=_demo)
    bench = commands.add_parser("bench", help="measure speed in the test window")
    bench.add_argument("--model", help="also measure this model, for example ollama:gemma4")
    bench.add_argument("--runs", type=int, default=20)
    bench.add_argument("--rounds", type=_at_least_one, help="rounds of each click game. Without it, one for every ten runs")
    bench.set_defaults(run=_bench)
    doctor = commands.add_parser("doctor", help="check what works on this computer")
    doctor.set_defaults(run=_doctor)
    inspect = commands.add_parser("inspect", help="show what Groundjump can read in the window behind this one")
    inspect.add_argument("--text", action="store_true", help="print the elements too, not only counts and timing")
    inspect.set_defaults(run=_inspect)
    key = commands.add_parser("key", help="store an API key in the OS credential store")
    key.add_argument("provider", choices=sorted(secrets.ENV_NAMES))
    key.add_argument("--delete", action="store_true")
    key.set_defaults(run=_key)
    model = commands.add_parser("model", help="choose the model, for example your Claude subscription")
    model.add_argument("choice", nargs="?", default="", help="a number, provider:model, or 'default'")
    model.set_defaults(run=_model)
    mic = commands.add_parser("mic", help="choose the microphone")
    mic.add_argument("choice", nargs="*", help="a number, part of the name, 'default', 'test', or 'compare' for every speech model")
    mic.set_defaults(run=_mic)
    voice = commands.add_parser("voice-setup", help="download a speech model")
    voice.add_argument("--size", default="small", choices=["tiny", "base", "small", "medium", "large-v3-turbo"])
    voice.set_defaults(run=_voice_setup)
    return parser


def _config(args: argparse.Namespace) -> Config:
    config = load(args.config)
    if args.config is None and STRAY.is_file():
        print(f"  note: {STRAY} in this folder is not used. Move it to {PLACE}, or name it with --config")
    config.model = args.model or model_choice.remembered() or config.model
    config.voice.name = naming.remembered() or config.voice.name
    config.base_url = args.base_url or config.base_url
    config.effort = args.effort or config.effort
    config.pace = args.pace or config.pace
    config.overlay = config.overlay and not args.no_overlay
    config.permissions = getattr(args, "permissions", config.permissions)  # not None, so that it also counts before "demo"
    if args.listen == "off" or args.order:
        config.voice.enabled = False
    elif args.listen:
        config.voice.listen = args.listen
    if config.voice.enabled:
        config.voice.microphone = args.mic or remembered() or config.voice.microphone
    return config


def _serve(args: argparse.Namespace, platform: Platform) -> int:
    """The exit code only says how it went when there was a single --order."""
    from .app import App

    worked = asyncio.run(App(_config(args), platform).run(args.order, interactive=not args.order))
    return 0 if worked or not args.order else 1


def _run(args: argparse.Namespace) -> int:
    from .platform.factory import create_platform

    platform = create_platform()
    platform.use_terminal_as_host()  # type: ignore[attr-defined]
    print("Groundjump")
    if not args.order and not naming.CHOICE.exists() and sys.stdin.isatty():
        _setup(args)
    return _serve(args, platform)


def _setup(args: argparse.Namespace) -> int:
    """Runs by itself at the first start. Enter keeps what is there, and nothing is downloaded without a yes."""
    print("\nA few questions. Press Enter to keep the choice with the star. Run 'groundjump setup' to change them later.")
    _ask_name()
    steps = ("The model that carries out longer orders", _model), ("Microphone", _mic), ("Speech model", _speech_model)
    for title, step in steps:
        print(f"\n{title}")
        try:
            step(argparse.Namespace(choice="" if step is _model else [], config=args.config if "config" in args else None))
        except (ModelError, VoiceError) as exc:
            print(f"  {exc}")
    print()
    return 0


def _ask_name() -> None:
    current = naming.remembered() or naming.DEFAULT
    while True:
        try:
            name = input(f"\nWhat do you want to call me? (* {current}) ").strip() or current
        except EOFError:
            return
        if not (trouble := naming.problem(name)):
            break
        print(f"  {trouble}")
    naming.remember(name)
    print(f'  {name} it is. Say "{name}" before an order. "Can I call you ..." changes it at any time.')


def _speech_model(_: argparse.Namespace) -> None:
    from .voice.whisper import SIZES_MB, download, graphics_card, installed

    have, wanted = installed(), "large-v3-turbo" if graphics_card() else "small"
    if wanted in have:
        print(f"  Whisper {wanted} is installed.")
        return
    print(f"  Best for this computer: Whisper {wanted}, {SIZES_MB[wanted]} MB from huggingface.co. It runs only here.")
    print(f"  Installed now: {', '.join(sorted(have)) or 'none, so there is no voice yet'}")
    try:
        if input("  Download it? (y/N) ").strip().casefold() in {"y", "yes"}:
            download(wanted)
            print("  Done.")
    except EOFError:
        print()


def _demo(args: argparse.Namespace) -> int:
    _windows_only("The demo window")
    from .demo.window import DemoWindow
    from .platform.factory import create_platform

    print("Groundjump demo: it can only see and touch the test window.")
    print('Try: "press new game then press centre", or "write Andrew an email with a haiku and send it"')
    with DemoWindow() as window:
        platform = create_platform(pin=window.hwnd)
        return _serve(args, platform)


def _at_least_one(text: str) -> int:
    if (number := int(text)) < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def _bench(args: argparse.Namespace) -> int:
    _windows_only("The benchmark")
    from .demo.bench import run

    return asyncio.run(run(args.model or "", args.runs, args.rounds))


def _doctor(args: argparse.Namespace) -> int:
    from .doctor import run

    return asyncio.run(run())


def _inspect(args: argparse.Namespace) -> int:
    from .doctor import inspect

    return inspect(show_text=args.text)


def _key(args: argparse.Namespace) -> int:
    if args.delete:
        secrets.delete_key(args.provider)
        print(f"Removed the {args.provider} key from the OS credential store.")
        return 0
    value = getpass.getpass(f"Paste the {args.provider} API key (it will not be shown): ").strip()
    if not value:
        print("Nothing was stored.")
        return 1
    secrets.store_key(args.provider, value)
    print(f"Stored the {args.provider} key in the OS credential store.")
    return 0


def _model(args: argparse.Namespace) -> int:
    allowed = load(getattr(args, "config", None)).claude_subscription
    found, choice = asyncio.run(model_choice.offers(subscription=allowed)), args.choice
    if not choice:
        print(model_choice.listing(found, model_choice.remembered()))
        print(model_choice.OTHERS)
        try:
            choice = input("Number, or Enter to keep it: ").strip()
        except EOFError:  # not started from a terminal
            print()
        if not choice:
            return 0
    spec = "" if choice.casefold() == "default" else model_choice.pick(choice, found)
    if spec:
        asyncio.run(_check_model(spec, allowed))
    model_choice.remember(spec)
    print(f"Model: {spec or 'the default'}")
    return 0


async def _check_model(spec: str, subscription: bool) -> None:
    """Is it installed and signed in? Asks the model nothing, so it costs nothing."""
    from .models.registry import create_model

    model = create_model(spec, base_url="http://localhost" if spec.startswith("custom") else "", subscription=subscription)
    try:
        await model.prepare()
    finally:
        await model.close()


def _mic(args: argparse.Namespace) -> int:
    found, choice = microphones(), " ".join(args.choice)
    if choice.casefold() in {"test", "compare"}:
        from .voice.check import run

        return run(args.config, compare=choice.casefold() == "compare")
    if not choice:
        print(listing(found, remembered()))
        try:
            choice = input("Number, or Enter to keep it: ").strip()
        except EOFError:  # not started from a terminal
            print()
        if not choice:
            return 0
    name = "" if choice.casefold() == "default" else pick(choice, found).name
    remember(name)
    print(f"Microphone: {name or 'the system default'}")
    return 0


def _voice_setup(args: argparse.Namespace) -> int:
    from .voice.whisper import SIZES_MB, download

    print(f"Downloading Whisper {args.size}, about {SIZES_MB[args.size]} MB, from huggingface.co ...")
    print(f"Saved in {download(args.size)}")
    return 0


def _windows_only(what: str) -> None:
    if sys.platform != "win32":
        raise PlatformError(f"{what} only exists on Windows so far")


if __name__ == "__main__":
    sys.exit(main())
