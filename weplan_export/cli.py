"""Command line interface: python -m weplan_export <command>."""
from __future__ import annotations

import argparse
import glob
import sys
import time

from .actions import STEPS
from .config import filter_scenarios, load_config, load_scenarios, order_by_market


def _keep_awake() -> None:
    """Windows: keep the PC from going to sleep while this process runs (a PC that sleeps mid-run
    makes Chromium fail with net::ERR_NETWORK_IO_SUSPENDED). The screen may still turn off; the
    request ends with the process."""
    if sys.platform == "win32":
        try:
            import ctypes
            ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        except Exception:
            pass


EXIT_BLOCKED = 3  # the account is suspended or logged out: do not run again automatically


def _scenario_files(patterns: list[str]) -> list[str]:
    files: list[str] = []
    for p in patterns or ["scenarios/*.yaml"]:
        matched = sorted(glob.glob(p)) or ([p] if not any(c in p for c in "*?[") else [])
        files += matched
    if not files:
        sys.exit("No scenario files found")
    return files


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="weplan_export", description="Automated table export for the Weplan dashboard")
    ap.add_argument("-c", "--config", default="config.yaml", help="config file (default: config.yaml)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("login", help="open a browser, log in manually and save the session")

    ins = sub.add_parser("inspect", help="save the rendered HTML of the date widget and result table")
    ins.add_argument("--headed", action="store_true")
    ins.add_argument("--view", default="macro", help="visualization to open (default: macro)")

    r = sub.add_parser("run", help="run scenarios")
    r.add_argument("files", nargs="*", help="scenario YAML files (default: scenarios/*.yaml)")
    r.add_argument("-k", "--only", action="append", help="run only scenarios whose name matches (glob, repeatable)")
    r.add_argument("-e", "--exclude", action="append", help="skip scenarios whose name matches (glob, repeatable)")
    r.add_argument("-t", "--tag", action="append", help="run only scenarios with this tag (repeatable)")
    r.add_argument("--headed", action="store_true", help="show the browser")
    r.add_argument("--slow-mo", type=int, default=None, help="slow down each action (ms)")
    r.add_argument("--trace", action="store_true", help="record a Playwright trace per scenario")
    r.add_argument("-x", "--stop-on-fail", action="store_true")
    r.add_argument("--isolated", action="store_true",
                   help="fresh browser context per scenario (default: all scenarios share one page)")
    r.add_argument("--dry-run", action="store_true", help="only print the expanded scenarios")
    r.add_argument("--resume", nargs="?", const="latest", default=None, metavar="RUN",
                   help="skip scenarios already finished in the latest run (or in downloads/_runs/RUN) "
                        "and run the rest")
    r.add_argument("--pause", metavar="SEC",
                   help="rest between exports: seconds or min-max, e.g. 30-60 (config: throttle.pause_between)")
    r.add_argument("--step-pause", metavar="SEC",
                   help="rest between the steps of one export, e.g. 2-5 (config: throttle.pause_between_steps)")
    r.add_argument("--market-pause", metavar="SEC",
                   help="rest after finishing a market, e.g. 300-600 (config: throttle.pause_after_market)")
    r.add_argument("--max-exports", type=int, metavar="N",
                   help="stop after N files; continue later with --resume (config: throttle.max_exports)")
    r.add_argument("--retries", type=int, default=0, metavar="N",
                   help="after the run, run the failed scenarios again up to N times (like --resume)")
    r.add_argument("--retry-wait", type=float, default=600, metavar="SEC",
                   help="wait before each retry (default: 600 s)")
    r.add_argument("--no-cleanup", action="store_true",
                   help="keep files of other months this time (config: cleanup.delete_other_months)")
    r.add_argument("--order", choices=["page", "market"], default=None,
                   help="page: each page for all markets, then the next page (default); "
                        "market: all pages of one market, then the next market")

    ls = sub.add_parser("list", help="list scenarios")
    ls.add_argument("files", nargs="*")

    sub.add_parser("steps", help="list available step types")

    args = ap.parse_args(argv)
    config = load_config(args.config)

    if args.cmd == "login":
        from .runner import interactive_login
        interactive_login(config)
        return 0

    if args.cmd == "inspect":
        from .runner import inspect_page
        inspect_page(config, headed=args.headed, view=args.view)
        return 0

    if args.cmd == "steps":
        for name, fn in sorted(STEPS.items()):
            doc = (fn.__doc__ or "").strip().splitlines()
            print(f"{name:16} {doc[0] if doc else ''}")
        return 0

    if args.cmd == "run":
        from .config import pause_range
        throttle = config.setdefault("throttle", {})
        for opt, key in (("pause", "pause_between"), ("step_pause", "pause_between_steps"),
                         ("market_pause", "pause_after_market"),
                         ("max_exports", "max_exports")):
            if getattr(args, opt) is not None:
                throttle[key] = getattr(args, opt)
        try:
            pause_range(throttle.get("pause_between"))
            pause_range(throttle.get("pause_between_steps"))
            pause_range(throttle.get("pause_after_market"))
        except ValueError as e:
            sys.exit(str(e))

    scenarios = load_scenarios(_scenario_files(args.files), config.get("vars"))
    if (getattr(args, "order", None) or config.get("run_order", "page")) == "market":
        scenarios = order_by_market(scenarios, (config.get("vars") or {}).get("markets"))

    if args.cmd == "list":
        for s in scenarios:
            print(f"{s.name:50} {','.join(s.tags):20} {s.source}")
        return 0

    scenarios = filter_scenarios(scenarios, args.only, args.tag, args.exclude)
    if not scenarios:
        sys.exit("No scenario matched")
    done: list[str] = []
    if args.resume:
        from .runner import completed_in_last_run
        report, finished = completed_in_last_run(config["output_dir"], args.resume)
        if report is None:
            sys.exit(f"--resume: no earlier run report found in {config['output_dir']}/_runs")
        done = [s.name for s in scenarios if s.name in finished]
        scenarios = [s for s in scenarios if s.name not in finished]
        print(f"Resuming from {report}: {len(done)} scenario(s) already done, {len(scenarios)} left.")
        if not scenarios:
            print("Nothing left to run.")
            return 0

    if args.dry_run:
        import yaml
        for s in scenarios:
            print(f"# {s.name}  ({s.source})")
            print(yaml.safe_dump(s.steps, allow_unicode=True, sort_keys=False))
        return 0

    print(f"Running {len(scenarios)} scenario(s):")
    t = config.get("throttle") or {}
    if any(t.get(k) for k in ("pause_between", "pause_between_steps", "pause_after_market", "max_exports")):
        print(f"Throttle: pause {t.get('pause_between_steps') or 0}s between steps, "
              f"{t.get('pause_between') or 0}s between exports, "
              f"{t.get('pause_after_market') or 0}s after each market, "
              f"max {t.get('max_exports') or 'unlimited'} file(s) this run")
    for s in scenarios:
        print(f"  - {s.name}")
    print()
    from .runner import run_scenarios
    _keep_awake()
    cleanup = not (args.resume or args.no_cleanup)
    attempt = 0
    try:
        while True:
            results = run_scenarios(scenarios, config, headed=True if args.headed else None,
                                    slow_mo=args.slow_mo, trace=args.trace, stop_on_fail=args.stop_on_fail,
                                    isolated=True if args.isolated else None, done=done, cleanup=cleanup)
            if all(r.ok for r in results):
                return 0
            if getattr(results, "blocked", False):
                print(f"\nAccount blocked or logged out: {results.stop_reason}. Not retrying.")
                return EXIT_BLOCKED
            # Stopped on purpose (Ctrl+C, browser closed, -x, export limit): never retry.
            if getattr(results, "stop_reason", None) or attempt >= args.retries:
                return 1
            attempt += 1
            finished = {r.scenario for r in results if r.ok}
            done = done + [s.name for s in scenarios if s.name in finished]
            scenarios = [s for s in scenarios if s.name not in finished]
            print(f"\n{len(scenarios)} scenario(s) not finished: retry {attempt}/{args.retries} "
                  f"in {args.retry_wait:g}s (same as --resume)", flush=True)
            time.sleep(max(args.retry_wait, 0))
            cleanup = False
    except KeyboardInterrupt:
        return 130
