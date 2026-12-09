import random
import sqlite3
import time

random.seed(3)
db = sqlite3.connect("/tmp/gary-demo/home/.gary/gary.db")
now = time.time()
rows = []
for d in range(1, 31):
    day = now - d * 86400
    wk = time.localtime(day).tm_wday
    n = max(3, int(random.gauss(26 if wk < 5 else 14, 7)))
    for _ in range(n):
        ts = day - random.random() * 40000
        model = random.choice(
            ["claude/claude-sonnet-5-5"] * 5
            + ["claude/claude-opus-5-5"] * 2
            + ["claude/claude-haiku-5-5"] * 3
        )
        inp = random.randint(6000, 48000)
        out = random.randint(200, 2400)
        rows.append(
            (
                None,
                ts,
                model,
                inp,
                out,
                int(inp * random.uniform(0.5, 0.9)),
                random.randint(0, 4000),
                random.randint(500, 1600),
                random.randint(3000, 40000),
            )
        )
db.executemany(
    "insert into usage(session_id,ts,model,input_tokens,output_tokens,cache_read_tokens,"
    "cache_write_tokens,first_token_ms,total_ms) values(?,?,?,?,?,?,?,?,?)",
    rows,
)
db.commit()
print(len(rows), "usage rows")
