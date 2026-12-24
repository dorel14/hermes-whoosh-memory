"""Corpus anglais des mesures : repris tel quel de ATLAS Memory (MIT License, Copyright (c)
2026 ATLAS contributors, https://github.com/MrAryavart/atlas-memory, scripts/atlas-bench.py),
pour comparer nos chiffres aux leurs sur les mêmes faits et les mêmes requêtes.

Fictif, sans donnée personnelle. ``GOLD`` : (fait, requête lexicale, paraphrase).
"""

from __future__ import annotations

import random

GOLD = [
    (
        "The deployment pipeline runs every Tuesday and Friday at 03:00 UTC.",
        "deployment pipeline schedule",
        "when do releases go out",
    ),
    (
        "Acme's enterprise plan costs $499 per month with unlimited seats.",
        "enterprise plan cost",
        "what do big customers pay",
    ),
    (
        "The support team answers tickets within four business hours.",
        "support ticket response time",
        "how fast does help reply",
    ),
    (
        "Invoices are issued on the first business day of each month.",
        "invoice issue date",
        "when do customers get billed",
    ),
    (
        "The staging database is reset every Sunday night.",
        "staging database reset",
        "how often is the test data wiped",
    ),
    (
        "Refunds are processed to the original payment method within ten days.",
        "refund processing time",
        "how long does money come back",
    ),
    (
        "The mobile app supports offline mode for up to 72 hours.",
        "offline mode limit",
        "can the phone app work without internet",
    ),
    (
        "API rate limits are 600 requests per minute per key.",
        "API rate limit requests",
        "how many calls can a client make quickly",
    ),
    (
        "Backups are encrypted with AES-256 and stored in two regions.",
        "backup encryption regions",
        "where are copies kept and how are they secured",
    ),
    (
        "The onboarding call lasts 45 minutes and covers workspace setup.",
        "onboarding call duration",
        "what happens on the first training session",
    ),
    (
        "Office parking permits cost $30 per quarter for staff.",
        "parking permit price",
        "how much do employees pay to park",
    ),
    (
        "The analytics dashboard refreshes every 15 minutes.",
        "dashboard refresh interval",
        "how fresh are the charts",
    ),
    (
        "New features ship behind a beta flag for two weeks first.",
        "beta flag rollout",
        "do updates go to everyone at once",
    ),
    (
        "The CRM syncs contacts nightly at midnight local time.",
        "CRM contact sync time",
        "when does the address book update",
    ),
    (
        "Training sessions are recorded and available for 90 days.",
        "training recording retention",
        "how long can people rewatch lessons",
    ),
    (
        "Account managers handle no more than 40 customers each.",
        "account manager caseload",
        "how many clients does each rep look after",
    ),
    (
        "Bug reports marked critical are fixed within 24 hours.",
        "critical bug fix window",
        "how fast do severe defects get repaired",
    ),
    (
        "The company holiday party is held on the second Friday of December.",
        "holiday party date",
        "when is the winter celebration",
    ),
    (
        "Security audits happen annually in March.",
        "security audit timing",
        "how often are systems checked for safety",
    ),
    (
        "The London office moved to 14 Finsbury Square in 2025.",
        "London office address",
        "where is the UK branch located",
    ),
]

ID_GOLD = [
    ("Ticket NET-4471 is owned by the billing team.", "NET-4471"),
    ("Order PO-20931 ships from the east depot.", "PO-20931"),
    ("Model XR-550 replaced the older XR-400 sensor.", "XR-550"),
    ("Bug 88213 was fixed in release 4.2.0.", "88213"),
    ("Customer account 5512-Z migrated to the new billing system.", "5512-Z"),
    ("The contract C-2024-118 renews in June.", "C-2024-118"),
    ("Room B-212 is booked for training on Mondays.", "B-212"),
    ("Part SKU 90871 is discontinued.", "90871"),
    ("Server node eu-west-3 handles failover.", "eu-west-3"),
    ("Policy HR-07 covers remote work allowances.", "HR-07"),
]

NOUNS = [
    "inventory",
    "warehouse",
    "shipping",
    "catalog",
    "supplier",
    "invoice",
    "vendor",
    "facility",
    "fleet",
    "portal",
    "toolkit",
    "module",
    "pipeline",
    "queue",
    "ledger",
    "schedule",
    "calendar",
    "ticket",
    "report",
    "archive",
]

VERBS = [
    "tracks",
    "stores",
    "mirrors",
    "organises",
    "validates",
    "summarises",
    "reports",
    "publishes",
    "exports",
    "imports",
    "labels",
    "archives",
    "queues",
    "drains",
]

THINGS = [
    "monthly summaries",
    "quarterly totals",
    "annual registries",
    "draft notes",
    "retry logs",
    "sorted batches",
    "clean copies",
    "review flags",
    "raw exports",
    "merged records",
    "stale entries",
    "audit trails",
]

PLACES = [
    "north region",
    "east depot",
    "central hub",
    "south yard",
    "west annex",
    "second floor",
    "main campus",
    "remote cluster",
]

IRRELEVANT = [
    "what is the capital of a country in the southern hemisphere",
    "explain how a refrigerator compressor works",
    "who won the football match last weekend",
    "write a short poem about autumn leaves",
    "how do you convert kilograms to pounds",
    "what time is sunrise in the mountains",
    "describe the water cycle in three sentences",
    "how does a bicycle gear shifter operate",
    "what are the rules of chess castling",
    "give me a recipe for vegetable soup",
    "how deep is the deepest ocean trench",
    "why do stars twinkle at night",
    "what is the boiling point of water at altitude",
    "how do birds migrate across continents",
    "what causes a rainbow to form after rain",
    "how is paper recycled in a mill",
    "what is the history of the printing press",
    "how do tides relate to the moon",
    "what is photosynthesis in simple terms",
    "how does a suspension bridge bear weight",
]


def distractors(n: int = 300, seed: int = 7) -> list[str]:
    rng = random.Random(seed)
    return [
        f"The {rng.choice(NOUNS)} {rng.choice(VERBS)} {rng.choice(THINGS)} "
        f"for the {rng.choice(PLACES)} and keeps them for {rng.randint(2, 200)} days."
        for _ in range(n)
    ]
