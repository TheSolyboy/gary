"""Invented memories for the README demo: a made-up person, Alex, and their life."""

import json
import random
from datetime import UTC, datetime, timedelta

random.seed(7)
NOW = datetime(2026, 11, 30, 20, 0, tzinfo=UTC)

C = {
    "homelab": [
        (
            "Alex runs a Proxmox host in the hallway closet with 64 GB of RAM",
            ["Proxmox", "Homelab"],
        ),
        ("The NAS holds photos, documents and the nightly backups", ["NAS", "Backup"]),
        (
            "The nightly backup runs at 03:00 and copies photos and documents to the NAS",
            ["Backup", "NAS"],
        ),
        (
            "Grafana on the Proxmox host shows disk, CPU and the UPS battery",
            ["Grafana", "Proxmox", "UPS"],
        ),
        ("Alex wants a warning when the NAS is more than 85 % full", ["NAS", "Alerts"]),
        ("The UPS gives the homelab about 25 minutes on battery", ["UPS", "Homelab"]),
        ("Docker build cache filled the server disk twice in November", ["Docker", "Homelab"]),
        (
            "Alex moved Home Assistant from a Raspberry Pi to a VM on Proxmox",
            ["Home Assistant", "Proxmox", "Raspberry Pi"],
        ),
        ("Restic keeps 7 daily, 4 weekly and 6 monthly snapshots", ["Restic", "Backup"]),
        ("The old Raspberry Pi now runs Pi-hole for the whole house", ["Raspberry Pi", "Pi-hole"]),
        ("Alex reaches the homelab from outside over WireGuard only", ["WireGuard", "Homelab"]),
        ("A typo in backup.sh broke the backup for three nights", ["Backup"]),
        ("Alex prefers Caddy over nginx for new services", ["Caddy", "Homelab"]),
        ("Home Assistant turns the hallway lights on at sunset", ["Home Assistant"]),
        ("The NAS has four 8 TB disks in RAID 5", ["NAS"]),
        ("Grafana alerts go to Alex's phone through ntfy", ["Grafana", "Alerts", "ntfy"]),
    ],
    "running": [
        ("Alex runs four times a week, with a long run on Sundays", ["Running", "Sunday long run"]),
        ("Alex is training for the Oslo half marathon in May", ["Running", "Oslo Half Marathon"]),
        ("The goal for the half marathon is under 1:45", ["Oslo Half Marathon"]),
        ("Alex's easy pace is about 5:40 per km", ["Running"]),
        ("The Sunday long run usually goes around the lake, 16 km", ["Sunday long run", "Running"]),
        ("Alex's left knee got sore after the 21 km run in October", ["Running", "Knee"]),
        ("The physio said to add two strength sessions a week for the knee", ["Knee", "Strength"]),
        ("Alex logs runs on a Garmin watch", ["Garmin", "Running"]),
        ("Alex likes interval sessions on Tuesday mornings before work", ["Running", "Intervals"]),
        (
            "New running shoes were bought in November: the second pair this year",
            ["Running", "Shoes"],
        ),
        ("Alex ran 142 km in November, the most in one month so far", ["Running"]),
        ("Rest days are Monday and Friday", ["Running"]),
    ],
    "lisbon": [
        ("Alex and Sam are going to Lisbon from 12 to 17 March", ["Lisbon", "Sam"]),
        ("The Lisbon flat is in Alfama and has a roof terrace", ["Lisbon", "Alfama"]),
        ("The flat in Alfama is booked and paid", ["Alfama"]),
        ("Maria recommended a small fado place near the flat", ["Maria", "Lisbon", "Fado"]),
        ("They want to ride tram 28 early in the morning before the crowds", ["Lisbon", "Tram 28"]),
        ("A day trip to Sintra is planned for the Tuesday, 16 March", ["Sintra", "Lisbon"]),
        ("Sintra train tickets are cheaper when booked in February", ["Sintra"]),
        (
            "Sam wants to try pastel de nata at the original bakery in Belem",
            ["Sam", "Belem", "Lisbon"],
        ),
        ("The flight to Lisbon leaves Friday at 07:10", ["Lisbon"]),
        (
            "Alex wants to bring the running shoes and run along the river in Lisbon",
            ["Lisbon", "Running"],
        ),
    ],
    "work": [
        ("Alex is a frontend developer on the Lighthouse app", ["Lighthouse", "Work"]),
        ("Priya leads the Lighthouse team", ["Priya", "Lighthouse"]),
        ("Lighthouse ships every second Thursday", ["Lighthouse"]),
        ("Tom reviews most of Alex's pull requests", ["Tom", "Work"]),
        ("Alex prefers small pull requests with one change each", ["Work"]),
        (
            "The Lighthouse release on 10 December includes the new onboarding",
            ["Lighthouse", "Onboarding"],
        ),
        ("Priya asked Alex to write the onboarding release notes", ["Priya", "Onboarding"]),
        ("Standup is at 09:15 on weekdays", ["Work"]),
        ("Alex works from home on Mondays and Fridays", ["Work"]),
        ("The design review for onboarding is with Tom and Priya", ["Tom", "Priya", "Onboarding"]),
        ("Alex dislikes meetings without an agenda", ["Work"]),
    ],
    "home": [
        ("Alex lives with Sam and a grey cat named Pixel", ["Sam", "Pixel"]),
        ("Pixel gets wet food at 07:00 and 18:00", ["Pixel"]),
        ("Pixel's vet check-up is due in January", ["Pixel", "Vet"]),
        ("Sam's birthday is on 9 February", ["Sam", "Birthday"]),
        ("Sam would like a film camera for the birthday", ["Sam", "Birthday"]),
        ("The Monstera in the living room needs water every 10 days", ["Monstera", "Plants"]),
        ("The basil on the kitchen window keeps dying in winter", ["Plants", "Kitchen"]),
        ("Alex cooks a big pot of chili on Sundays for the week", ["Cooking", "Sunday"]),
        ("Alex is reading Project Hail Mary", ["Books"]),
        ("Alex and Sam watch one film every Friday", ["Sam", "Films"]),
        ("Sam is vegetarian, Alex is not", ["Sam", "Cooking"]),
        ("The flat's heating bill went up 30 % in November", ["Bills"]),
    ],
    "gary": [
        ("Alex wants short answers, with details only when asked", ["Gary", "Preferences"]),
        ("Alex writes to Gary in English and sometimes in Norwegian", ["Gary", "Preferences"]),
        ("Alex likes a weekly summary of jobs every Sunday evening", ["Gary", "Jobs"]),
        ("Gary should never run a deploy without asking first", ["Gary", "Approval"]),
        ("Alex uses Gary on the phone mostly on the bus", ["Gary", "Phone"]),
        ("Merlin is the agent Alex uses for reading the news", ["Merlin", "News"]),
        ("Percival is the agent for the homelab", ["Percival", "Homelab"]),
    ],
}

OBS = [
    (
        "Alex gets most done on interval days, and usually plans the week on Sunday evening",
        ["Running", "Planning"],
    ),
    ("Backups break after manual edits to backup.sh more than from anything else", ["Backup"]),
    ("Alex asks about the homelab most on weekends", ["Homelab"]),
    ("Trips get planned with Sam, and Sam picks the food", ["Sam", "Lisbon"]),
    ("Alex's knee trouble follows weeks with more than 45 km", ["Knee", "Running"]),
    ("Work questions cluster before Lighthouse releases", ["Lighthouse", "Work"]),
    ("Alex prefers fixes done directly over a list of options", ["Preferences", "Gary"]),
]

EXP = [
    ("Gary found the backup typo and fixed backup.sh", ["Backup", "Gary"]),
    ("Gary freed 41 GB of Docker cache on the server", ["Docker", "Homelab"]),
    ("Gary made a page that shows November's runs", ["Running", "Gary"]),
    ("Gary set up the NAS disk warning as a job", ["NAS", "Jobs"]),
    ("Gary drafted the onboarding release notes for Priya", ["Onboarding", "Priya"]),
    ("Gary compared three film cameras for Sam's birthday", ["Sam", "Birthday"]),
    ("Gary looked up the Sintra train prices", ["Sintra"]),
    ("Gary moved the Grafana alerts from email to ntfy", ["Grafana", "ntfy"]),
]

VARIANTS = [
    "{} (said again on {})",
    "{}, according to a chat on {}",
    "{}; Alex confirmed it on {}",
]

DOCS = [
    "chat: fix the nightly backup",
    "chat: planning Lisbon",
    "notes/running-plan.md",
    "chat: weekly review",
    "chat: onboarding release notes",
    "notes/homelab.md",
]

memories, meta = [], []


def when():
    days = random.random() ** 1.6 * 60
    return (NOW - timedelta(days=days, minutes=random.randint(0, 1400))).isoformat()


def add(text, entities, kind):
    memories.append(text)
    meta.append({"type": kind, "entities": entities, "date": when(), "doc": random.choice(DOCS)})


for items in C.values():
    for text, ents in items:
        add(text, ents, "world")
for text, ents in OBS:
    add(text, ents, "observation")
for text, ents in EXP:
    add(text, ents, "experience")
# repeats, so clusters are dense the way a real bank is
pool = [x for items in C.values() for x in items]
for _ in range(110):
    text, ents = random.choice(pool)
    day = (NOW - timedelta(days=random.randint(1, 60))).strftime("%-d %B")
    kind = random.choices(["world", "experience", "observation"], [6, 3, 1])[0]
    add(random.choice(VARIANTS).format(text, day), ents, kind)


# the long tail: many smaller topics, so the picture has many clusters like a real bank
TOPICS = {
    "Kitchen": ["the dishwasher", "the oven", "the coffee grinder", "the spice drawer"],
    "Garden": ["the tomatoes", "the balcony boxes", "the compost", "the lavender"],
    "Car": ["the winter tyres", "the service", "the parking permit", "the charger"],
    "Bike": ["the commuter bike", "the chain", "the brake pads", "the lights"],
    "Guitar": ["the new strings", "the chord practice", "the Tuesday lesson", "the capo"],
    "Photography": ["the 35 mm lens", "the photo backup", "the darkroom class", "the film rolls"],
    "Finance": ["the savings goal", "the index fund", "the tax return", "the insurance"],
    "Health": ["the dentist", "the sleep tracker", "the vitamin D", "the eye test"],
    "Mum": ["Mum's visit", "Mum's birthday", "Mum's new phone", "Mum's garden"],
    "Dad": ["Dad's boat", "Dad's knee", "Dad's fishing trip", "Dad's laptop"],
    "Board games": ["the Friday game night", "Wingspan", "the new expansion", "Catan"],
    "Kubernetes": ["the k3s cluster", "the ingress", "the certificates", "the node upgrade"],
    "Postgres": ["the slow query", "the vacuum job", "the replica", "the backup dump"],
    "Rust": ["the side project", "the borrow checker", "the CLI tool", "the async runtime"],
    "Design system": ["the button tokens", "the dark theme", "the icon set", "the spacing scale"],
    "Hiring": ["the frontend role", "the take-home task", "the interview loop", "the offer"],
    "Conference": ["the talk proposal", "the slides", "the hotel", "the flight"],
    "Newsletter": ["the weekly issue", "the subscriber count", "the draft", "the sponsor"],
    "Podcast": ["the episode list", "the microphone", "the guest", "the editing"],
    "Climbing": ["the bouldering gym", "the new shoes", "the V4 problem", "the chalk bag"],
    "Swimming": ["the Thursday swim", "the 1 km goal", "the goggles", "the pool hours"],
    "Japan trip": ["the rail pass", "Kyoto", "the ryokan", "the cherry blossom dates"],
    "Cabin": ["the cabin weekend", "the firewood", "the boat", "the well pump"],
    "Taxes": ["the deduction", "the receipts", "the deadline", "the accountant"],
    "Smart home": ["the motion sensor", "the thermostat", "the door lock", "the hallway lights"],
    "Reading": ["the book club", "the sci-fi list", "the library loan", "the Kindle"],
    "Films": ["the Friday film", "the watch list", "the cinema club", "the director"],
    "Coffee": ["the espresso machine", "the beans", "the grinder setting", "the milk jug"],
    "Language": ["the Spanish course", "the Duolingo streak", "the verb list", "the tutor"],
    "Volunteering": ["the food bank", "the Saturday shift", "the sign-up", "the coordinator"],
    "Lighthouse": [
        "the analytics bug",
        "the release checklist",
        "the sprint goal",
        "the flaky test",
    ],
    "Homelab": ["the switch", "the fan noise", "the ZFS pool", "the VLANs"],
    "Running": ["the tempo run", "the race bib", "the heart rate zones", "the cooldown"],
}
VERBS = [
    "came up together with",
    "was sorted out along with",
    "should be checked before",
    "is planned around",
    "is linked to",
    "got easier after",
    "was talked about next to",
    "waits for",
    "comes before",
    "went well with",
]
WHEN = [
    "next week",
    "in January",
    "this weekend",
    "before the holidays",
    "in spring",
    "after work",
    "on Saturday",
    "in March",
    "this month",
    "soon",
]
names = list(TOPICS)
weights = [1 / (i + 1) ** 0.6 for i in range(len(names))]
random.shuffle(names)
for _ in range(3400):
    topic = random.choices(names, weights)[0]
    a, b = random.sample(TOPICS[topic], 2)
    text = f"{a[0].upper() + a[1:]} {random.choice(VERBS)} {b} {random.choice(WHEN)}"
    ents = [topic]
    if random.random() < 0.05:
        ents.append(random.choice(names))
    kind = random.choices(["world", "experience", "observation"], [45, 12, 43])[0]
    memories.append(text)
    meta.append(
        {
            "type": kind,
            "entities": ents,
            "date": (
                NOW - timedelta(days=random.random() ** 1.3 * 180, minutes=random.randint(0, 1400))
            ).isoformat(),
            "doc": f"chat-{random.randint(1, 400)}",
            "tail": True,
        }
    )

order = sorted(range(len(memories)), key=lambda i: meta[i]["date"])
state = {
    "memories": [memories[i] for i in order],
    "meta": [meta[i] for i in order],
    "operations": {},
    "env": {},
    "starts": 0,
}
with open("/tmp/gary-demo/memory.json", "w") as out:
    json.dump(state, out)
print(len(memories), "memories")
