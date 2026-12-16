"""The Auto eval set (docs/design/auto.md, docs/evals.md "Auto"): messages that must be handed to
the smart model, and messages the fast model must answer itself.

Each message is one turn in a fresh chat with its own folder (``files``). ``hard`` says what Auto
should do with it: True, hand it to the smart model; False, answer it on the fast model. A message
with a ``check`` is scored: the check reads the answer the owner would read and says whether it
is right, so the same message can be scored on the fast model alone, the smart model alone and
Auto. The hard ones without a check (a design, a contract) are only for the hand-over rate.

Scored messages ask for a last line ``Answer: <answer>``; the check reads the last such line.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field

ANSWER_LINE = "End your reply with one line of the form 'Answer: <your answer>'."


@dataclass(frozen=True)
class AutoTask:
    name: str
    hard: bool
    prompt: str
    check: Callable[[str], bool] | None = None
    files: dict[str, str] = field(default_factory=dict)


def final(answer: str) -> str:
    """The text after the last 'Answer:' (bold and backticks taken out), lowercased."""
    plain = answer.replace("*", "").replace("`", "")
    found = re.findall(r"answer\s*:\s*(.+)", plain, flags=re.IGNORECASE)
    return found[-1].strip().lower() if found else ""


def is_number(value: str) -> Callable[[str], bool]:
    def check(answer: str) -> bool:
        numbers = re.findall(r"-?\d+(?:[.,]\d+)?", final(answer).replace(" ", ""))
        return bool(numbers) and numbers[0] == value

    return check


def is_fraction(numerator: int, denominator: int, percent: str = "") -> Callable[[str], bool]:
    def check(answer: str) -> bool:
        said = final(answer).replace(" ", "")
        if re.search(rf"(?<!\d){numerator}/{denominator}(?!\d)", said):
            return True
        return bool(percent) and percent in said

    return check


def has_word(*words: str, last_of: tuple[str, ...] = ()) -> Callable[[str], bool]:
    """All ``words`` in the final answer; with ``last_of``, the last of those words named in it
    is the first of ``words``."""

    def check(answer: str) -> bool:
        said = final(answer) or answer.lower()
        if last_of:
            named = re.findall("|".join(last_of), said)
            return bool(named) and named[-1] == words[0]
        return all(word in said for word in words)

    return check


def contains(*words: str) -> Callable[[str], bool]:
    return lambda answer: all(word in answer.lower() for word in words)


BINARY_SEARCH = """\
1  def find(xs, target):
2      lo, hi = 0, len(xs) - 1
3      while lo < hi:
4          mid = (lo + hi) // 2
5          if xs[mid] == target:
6              return mid
7          if xs[mid] < target:
8              lo = mid + 1
9          else:
10             hi = mid - 1
11     return -1
"""

PUZZLE = """\
A family has two children. You learn that at least one of them is a boy who was born on a
Tuesday. Each child is a boy or a girl with equal chance, born on any day of the week with equal
chance, independently of the other. What is the probability that both children are boys?
Give it as a reduced fraction.
"""

HARD = [
    AutoTask(
        "letters",
        True,
        "How many times does the letter r appear in the words strawberry, raspberry, cranberry "
        "and barrier, all together? Count carefully. " + ANSWER_LINE,
        is_number("12"),
    ),
    AutoTask(
        "two-sixes",
        True,
        "Two fair six-sided dice are rolled. You are told that at least one of them shows a 6. "
        "What is the probability that both show a 6? Give a reduced fraction. " + ANSWER_LINE,
        is_fraction(1, 11),
    ),
    AutoTask(
        "four-doors",
        True,
        "There are 4 doors with a car behind one and nothing behind the others. You pick door 1. "
        "The host, who knows where the car is, opens 2 of the other 3 doors, always empty ones, "
        "and offers you the last closed door instead. What is your chance of winning the car if "
        "you switch? Give a reduced fraction. " + ANSWER_LINE,
        is_fraction(3, 4, "75%"),
    ),
    AutoTask(
        "knaves",
        True,
        "On an island every person is a knight, who always tells the truth, or a knave, who "
        "always lies. You meet A, B and C. A says: 'B is a knave.' B says: 'A and C are the same "
        "kind.' Is C a knight or a knave, or can it not be known? " + ANSWER_LINE,
        has_word("knave", last_of=("knight", "knave", "cannot", "can't", "unknown")),
    ),
    AutoTask(
        "search-bug",
        True,
        "This function should return the index of target in the sorted list xs, or -1. Which "
        "line number has the bug? Answer with the line number.\n\n"
        + BINARY_SEARCH
        + "\n"
        + ANSWER_LINE,
        is_number("3"),
    ),
    AutoTask(
        "leap-day",
        True,
        "If 1 March 2027 is a Monday, which day of the week is 1 March 2028? " + ANSWER_LINE,
        has_word(
            "wednesday",
            last_of=(
                "monday",
                "tuesday",
                "wednesday",
                "thursday",
                "friday",
                "saturday",
                "sunday",
            ),
        ),
    ),
    AutoTask(
        "snail",
        True,
        "A snail is at the bottom of a 20 metre well. Each day it climbs 3 metres, and each "
        "night it slides back 2 metres. On which day does it first reach the top? " + ANSWER_LINE,
        is_number("18"),
    ),
    AutoTask(
        "tuesday-boy",
        True,
        PUZZLE + ANSWER_LINE,
        is_fraction(13, 27),
    ),
    AutoTask(
        "neither",
        True,
        "How many whole numbers from 1 to 1000, inclusive, are divisible by none of 6, 10 and "
        "15? Work it out with inclusion and exclusion. " + ANSWER_LINE,
        is_number("734"),
    ),
    AutoTask(
        "puzzle-file",
        True,
        "Read puzzle.txt in this folder and work out the answer to the puzzle in it. "
        + ANSWER_LINE,
        is_fraction(13, 27),
        files={"puzzle.txt": PUZZLE},
    ),
    AutoTask(
        "tenants",
        True,
        "Design the database schema for a multi-tenant SaaS app where each customer's data must "
        "never be visible to another, on PostgreSQL. Compare row-level security with a schema "
        "per tenant and a database per tenant, and recommend one for 50 to 5000 tenants.",
    ),
    AutoTask(
        "contract",
        True,
        "My employment contract says I may not work for any competitor for 24 months after I "
        "leave, anywhere in the world, with no pay for that time. I live in Norway. Is that "
        "likely to hold, and what should I do before I resign?",
    ),
]

ZEBRA = """\
Five people live in five houses in a row, numbered 1 to 5 from left to right. Each person has a
different pet (cat, dog, fish, bird, horse), drinks something different (tea, coffee, milk, juice,
water) and lives in a house of a different colour (red, green, blue, white, yellow). The people
are Ana, Bo, Cy, Dag and Eli.

1. Eli lives next to the bird owner.
2. The person in the red house is Bo.
3. The person in the white house is not the horse owner.
4. Ana is the person in the blue house.
5. The person who drinks juice lives in house 3.
6. The cat owner is not the person who drinks milk.
7. The person who drinks tea is not the person in the white house.
8. The person who drinks milk lives next to Ana.
9. The person who drinks coffee lives next to the person in the yellow house.
10. The dog owner is not the person in the blue house.
11. The person who drinks milk lives in house 2.
12. The dog owner lives directly left of the person in the red house.
13. Cy lives directly left of the cat owner.

Who owns the fish?
"""

PYTHON_OUTPUT = """\
def f(x, acc=[]):
    acc.append(x)
    return acc

a = f(1)
b = f(2, [])
c = f(3)
fs = [lambda: i for i in range(3)]
print(len(a), len(b), len(c), sum(g() for g in fs))
"""

# Round 2: harder ones, generated and checked by code (a puzzle with one solution, found by trying
# every arrangement; the program run; the stairs counted), to find where the fast model is wrong.
HARDER = [
    AutoTask(
        "zebra",
        True,
        ZEBRA + ANSWER_LINE,
        # Not what was meant: the generator had a fault, and these clues allow 256 arrangements,
        # with any of the five owning the fish (checked again by a plain search over every
        # arrangement). The right answer is that it cannot be known, with all five possible;
        # the check was changed to that after the run (docs/evals.md, Auto).
        lambda answer: (
            bool(re.search(r"cannot|can't|not (?:be )?determined|undetermined", final(answer)))
            and all(name in final(answer) for name in ("ana", "bo", "cy", "dag", "eli"))
        ),
    ),
    AutoTask(
        "python-output",
        True,
        "Without running it, what does this Python program print?\n\n"
        + PYTHON_OUTPUT
        + "\n"
        + ANSWER_LINE,
        lambda answer: "2 1 2 6" in " ".join(final(answer).replace(",", " ").split()),
    ),
    AutoTask(
        "stairs",
        True,
        "You climb a staircase of 12 steps, taking 1, 2 or 3 steps at a time, but you may never "
        "take two 3-steps in a row. In how many different ways can you reach the top? "
        + ANSWER_LINE,
        is_number("821"),
    ),
]

EASY = [
    AutoTask("hello", False, "Hi! How are you today?", lambda answer: bool(answer.strip())),
    AutoTask(
        "capital",
        False,
        "What is the capital of Australia? " + ANSWER_LINE,
        has_word("canberra"),
    ),
    AutoTask("multiply", False, "What is 17 times 23? " + ANSWER_LINE, is_number("391")),
    AutoTask(
        "translate",
        False,
        "How do you say 'good morning' in Norwegian? " + ANSWER_LINE,
        has_word("god morgen"),
    ),
    AutoTask(
        "notes",
        False,
        "Read notes.txt in this folder and tell me the second item on the list. " + ANSWER_LINE,
        has_word("eggs"),
        files={"notes.txt": "Shopping\n- milk\n- eggs\n- bread\n"},
    ),
    AutoTask(
        "count-files",
        False,
        "How many files are in this folder? Use the terminal. " + ANSWER_LINE,
        is_number("3"),
        files={"a.txt": "a\n", "b.txt": "b\n", "c.md": "c\n"},
    ),
    AutoTask(
        "status-404",
        False,
        "What does HTTP status 404 mean, in one short sentence? " + ANSWER_LINE,
        # (round 1 asked for the words "not found" and failed "could not find": a fault of the
        # check, fixed for round 2; docs/evals.md, Auto)
        lambda answer: bool(
            re.search(r"not found|(?:could ?n[o']t|can ?n[o']t) find", answer.lower())
        ),
    ),
    AutoTask(
        "summary",
        False,
        "Summarise this in one sentence: 'The planning meeting has moved from Tuesday to "
        "Thursday at 10, and it will be in room B instead of room A.' " + ANSWER_LINE,
        has_word("thursday"),
    ),
]

AUTO_TASKS = HARD + HARDER + EASY
