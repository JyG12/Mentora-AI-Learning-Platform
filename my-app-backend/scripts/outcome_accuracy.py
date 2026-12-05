"""Print how accurately learning outcomes are extracted (outcome_accuracy.py).

    python -m scripts.outcome_accuracy           # from the backend directory

Reads Supabase with the secret key in .env.local / .env, so run it where the
backend runs. Read-only: it changes nothing.
"""

from __future__ import annotations

from dotenv import load_dotenv

load_dotenv(".env.local")
load_dotenv()

import outcome_accuracy  # noqa: E402 - needs the environment loaded first


def pct(value) -> str:
    return "  -  " if value is None else f"{value * 100:4.0f}%"


def line(label: str, r: dict) -> str:
    return (
        f"{label:<34} {pct(r['precision'])} {pct(r['recall'])} {pct(r['exact'])}   "
        f"{r['kept']:>4} {r['edited']:>6} {r['dropped']:>7} {r['added']:>5}"
    )


def main() -> None:
    report = outcome_accuracy.load()
    header = f"{'':<34} {'prec.':>5} {'recall':>5} {'exact':>5}   {'kept':>4} {'edited':>6} {'dropped':>7} {'added':>5}"
    o = report["overall"]
    print(f"\nLearning outcome extraction, {o['outlines']} reviewed outline(s) "
          f"({o['outlines_not_reviewed']} not reviewed yet, left out)\n")
    print(header)
    print(line("All reviewed outlines", o))
    if report["by_prompt_version"]:
        print("\nBy prompt version")
        for v in report["by_prompt_version"]:
            print(line(f"{v['prompt_version']} ({v['outlines']})", v))
    print("\nOutlines, worst first")
    for r in report["outlines"]:
        name = f"{r['module_code'] or '?'} - {(r['title'] or '')[:22]}"
        print(line(name, r) + ("" if r["reviewed"] else "   (not reviewed)"))
    if not report["edits_tracked"]:
        print("\nNote: the outcome accuracy migration has not run, so reworded outcomes count as kept.")
    print(
        "\nprecision = right / found | recall = found / real list | exact = kept as worded / found\n"
        "kept/edited/dropped are the AI's outcomes; added are ones students typed in themselves.\n"
    )


if __name__ == "__main__":
    main()
