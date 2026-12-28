"""Long chats written straight into a throwaway Gary home: python e2e/seed_long_chat.py HOME.
Prints "name id" for each. e2e/chat-window.spec.ts runs it."""

import sys
from pathlib import Path

from gary.store import Store

store = Store(Path(sys.argv[1]) / "gary.db")
ANSWER = """Here is what I found in the backup job.

- The target disk was **renamed**, so the copy went nowhere.
- `rsync` returned 23, and the script ignored it.

```bash
rsync -a --delete /srv/data/ /mnt/backup/data/
echo "exit $?"
```

| Mount | Used | Free |
|---|---|---|
| /srv | 71 % | 290 GB |
"""


def say(session: str, text: str) -> None:
    store.add_message(session, "user", [{"type": "text", "text": text}], speaker="owner", said=text)


def work(session: str, call: str, text: str) -> None:
    tool = {"type": "tool_use", "id": call, "name": "terminal", "input": {"command": "df -h"}}
    store.add_message(session, "assistant", [{"type": "text", "text": "Looking."}, tool])
    result = {"type": "tool_result", "tool_use_id": call, "content": "line of log output\n" * 40}
    store.add_message(session, "user", [result])
    store.add_message(session, "assistant", [{"type": "text", "text": text}])


def chat(title: str) -> str:
    session = store.create_session(model="lokal/compact-test", cwd="", profile="default")
    store.set_title(session.id, title)
    return session.id


# four messages a turn: 12, 200, 1000 and 4000 messages
for name, turns in (("short", 3), ("medium", 50), ("long", 250), ("huge", 1000)):
    session = chat(f"Chat {name}")
    for n in range(turns):
        say(session, f"Question {name}-{n}: check the backup again, please.")
        work(session, f"call_{name}_{n}", f"{ANSWER}\nDone with question {n}. END-{name}-{n}")
    print(name, session)

# one message and one very long answer, as when an orchestrator works on its own for hours
session = chat("Chat answer")
say(session, "Question answer-0: go through every disk.")
for n in range(150):
    work(session, f"call_answer_{n}", f"Disk {n} is fine. END-answer-{n}")
print("answer", session)
