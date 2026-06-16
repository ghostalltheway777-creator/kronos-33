"""
Kronos Eval — måler om systemet FAKTISK virker.

Et verdensklasse-system kan bevise sin egen kvalitet med et tal. Vi kører
orchestra mod et sæt kendte kodeopgaver og måler hvor mange der ender med kode
der rent faktisk består sine egne tests (runner'ens ground truth — ikke en
LLM-mening). Kør det igen efter en ændring og se om scoren stiger.

    python main.py eval
"""
import asyncio
from . import orchestra

# Selvstændige opgaver der hver producerer en funktion + en pytest-test, så
# runner'en kan køre dem og give et ægte pass/fail.
DEFAULT_TASKS = [
    "Skriv en funktion is_prime(n) i is_prime.py der returnerer True for primtal, "
    "plus pytest i test_is_prime.py der tester 2, 3, 4, 17 og 1.",
    "Skriv en funktion reverse_words(s) i reverse_words.py der vender rækkefølgen "
    "af ord i en sætning, plus pytest i test_reverse_words.py.",
    "Skriv en funktion flatten(nested) i flatten.py der fladgør en liste af lister "
    "ét niveau, plus pytest i test_flatten.py.",
]


async def run_eval(tasks: list[str] | None = None, emit=None) -> dict:
    tasks = tasks or DEFAULT_TASKS
    rows = []
    for goal in tasks:
        report = await orchestra.run(goal, execute_code=True, emit=emit)
        ex = report.get("execution", {})
        rows.append({
            "goal": goal.split(".")[0][:55],
            "passed": bool(ex.get("passed")),
            "tests_ran": bool(ex.get("tests_ran")),
            "tests_passed": bool(ex.get("tests_passed")),
            "accepted": report["accepted"],
            "total": report["total"],
            "rounds": report["rounds"],
        })
    passed = sum(1 for r in rows if r["passed"])
    return {
        "rows": rows,
        "passed": passed,
        "total": len(rows),
        "score": round(100 * passed / len(rows)) if rows else 0,
    }


if __name__ == "__main__":
    res = asyncio.run(run_eval())
    print(f"\nEval score: {res['score']}% ({res['passed']}/{res['total']} bestod ægte kørsel)")
    for r in res["rows"]:
        print(f"  {'✓' if r['passed'] else '✗'} {r['goal']}  "
              f"[{r['accepted']}/{r['total']} godkendt, {r['rounds']} runde(r)]")
