# SPDX-License-Identifier: AGPL-3.0-only

"""The search the app makes of the articles it holds (the frontend's
features/search/matches.ts) finds what the server's words do: this writes what
the server answers for a set of articles to a file, which the frontend's tests
compare theirs with. After a change of the search, run it with WRITE=1."""

import json
import os
import unicodedata
from datetime import timedelta
from pathlib import Path
from urllib.parse import quote

from articles import NOW, add_item, add_source, set_state, set_text
from json_requests import send

FILE = Path(__file__).parent / "fixtures/offline_search.json"
LONG = "word " * 60
DECOMPOSED = unicodedata.normalize("NFD", "한글 résumé")
# Title, text.
ARTICLES = [
    ("Kernels explained", "Nothing else to see here."),
    ("Weekly notes", "Some words about **kernels** and [other things](https://a.b/c)."),
    ("Électricité", "The price of électricité, in C++ and e-mail: open-source, 3,5 %."),
    ("Open source", f"{LONG}An open door. {LONG}The open source kernel, an open one."),
    (
        "Openness",
        "> A quote\n\n- openSUSE\n- snake_case\n\n| a | b |\n|---|---|\n| c | d |",
    ),
    ("No text", None),
    ("News", "Before. 新東京駅が開業しました。 After."),
    ("新しいiPhoneの写真", "カメラとガラス"),
    ("News", "我们在北京大学学习"),
    ("News", "ผมชอบดื่มกาแฟที่บ้าน"),
    ("커피를 좋아해요", DECOMPOSED),
    ("News", "तेल महंगा, आज हिन्दी दिवस, यह सड़क बंद, क्\u200dष"),
    ("News", "هذا بَيْت كبير، مهم جدًا اليوم، שָׁלוֹם עולם"),
]
QUERIES = [
    "kernel",
    "kernels",
    "kernels ",
    "kernel ",
    "KERNELS other",
    "electricite",
    "élec",
    "c++",
    "e-mail",
    "email",
    '"open source"',
    "open source",
    '"source open"',
    "open -source",
    'open -"open door"',
    "-open",
    "snake",
    "case",
    '"c d"',
    "a.b",
    "3,5",
    "text",
    "word",
    '"',
    "東京",
    "駅が開",
    "京東",
    "iphone",
    "phone",
    "ガラス",
    "カラス",
    "大学",
    "北大",
    "กาแฟ",
    "ทบ",
    "한글",
    "resume",
    "커피",
    "피를",
    "तेल",
    "ताल",
    "हिन्दी",
    "हिन्",
    "सडक",
    "क्ष",
    "بيت",
    "بَيْت",
    "جدا",
    "يت",
    "שלום",
    "לום",
]


def test_the_apps_search_is_checked_against_this(run, app, asgi_get):
    async def body(db, headers):
        source = add_source(db, "One")
        articles = []
        for n, (title, text) in enumerate(ARTICLES, start=1):
            # By twos at the same time.
            seen = NOW + timedelta(minutes=n // 2)
            item = add_item(db, source, n, title=title, seen=seen)
            set_state(db, item, starred_at=NOW if n % 2 else None)
            if text:
                set_text(db, item, text)
            _, answer = await send(app, asgi_get, headers, "GET", f"/api/items/{item}")
            keys = ("id", "title", "text", "listed_at", "starred")
            articles.append({key: answer[key] for key in keys})

        async def ask(query):
            status, answer = await send(
                app, asgi_get, headers, "GET", f"/api/search?{query}"
            )
            assert status == 200, answer
            return answer["items"]

        found = {}
        for q in QUERIES:
            rows = await ask(f"q={quote(q)}")
            latest = await ask(f"q={quote(q)}&order=latest&starred=true")
            found[q] = {
                "rows": [[row["id"], row["snippet"]] for row in rows],
                "latest_starred": [row["id"] for row in latest],
            }
        return {"articles": articles, "found": found}

    made = json.dumps(run(body), ensure_ascii=False, separators=(",", ":")) + "\n"
    if os.environ.get("WRITE"):
        FILE.write_text(made, encoding="utf-8")
    assert FILE.read_text(encoding="utf-8") == made, "run this test with WRITE=1"
