"""Populate DriftWatch using real labeled replay requests, in window order."""

import argparse
import os
import sys

import httpx

STAGES = {"normal": (1, 2), "gradual": (3, 4), "sudden": (5, 6),
          "concept": (7, 8, 9), "recovery": (10, 11, 12)}


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # Do not echo argv, even on malformed --api-key arguments.
        self.exit(2, "Invalid replay arguments. Run with --help for usage.\n")


def main(argv=None, *, transport=None) -> int:
    parser = Parser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--api-key", default=os.getenv("DRIFTWATCH_API_KEY"),
                        help="Prefer DRIFTWATCH_API_KEY to avoid shell history.")
    parser.add_argument("--scenario", choices=["all", *STAGES], default="all",
                        help="All stages in 12 windows, or one scenario across all 12.")
    args = parser.parse_args(argv)
    headers = {"X-API-Key": args.api_key} if args.api_key else {}
    sequence = STAGES if args.scenario == "all" else {args.scenario: range(1, 13)}
    print("Window  Scenario   Status                    Max PSI  Alert                    Risk (EXPERIMENTAL)")
    try:
        with httpx.Client(base_url=args.api_url, headers=headers, timeout=120,
                          transport=transport, follow_redirects=False) as client:
            for name, windows in sequence.items():
                for window in windows:
                    response = client.post("/monitor/run", json={
                        "scenario": name, "window": window, "labeled_mode": True})
                    response.raise_for_status()
                    run = response.json()
                    risk = run["risk"]["probability"]
                    psi = run["metrics"].get("max_psi")
                    risk_text = "n/a" if risk is None else f"{risk:.2%}"
                    psi_text = "n/a" if psi is None else f"{psi:.4f}"
                    line = (f"{window:>6}  {name:<9}  {run['status']:<24}  {psi_text:>7}  "
                            f"{run['decision']['level']:<24} {risk_text}")
                    print(line.replace(args.api_key, "[redacted]") if args.api_key else line, flush=True)
    except httpx.HTTPStatusError as exc:
        code = exc.response.status_code
        tip = {401: "Supply DRIFTWATCH_API_KEY.", 403: "Check the API key.",
               429: "Wait for the rate limit to reset.", 503: "Check /ready and local artifacts."}
        print(f"Stopped at window {window} (HTTP {code}). {tip.get(code, 'Check the API.')}",
              file=sys.stderr)
        return 1
    except (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError):
        print("Replay stopped. Check the API address, credentials and response format.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
