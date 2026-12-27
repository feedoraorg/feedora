# SPDX-License-Identifier: AGPL-3.0-only

from feedora.ai.client import Target
from feedora.audio.pace import FIRST_PACE, learn_pace, pace

KOKORO = Target(1, "https://openrouter.ai/api/v1", None, "hexgrad/kokoro-82m")


def test_a_pace_is_learned_per_model_and_voice_within_bounds(run):
    async def body(db, headers):
        first = pace(db, KOKORO, "af_heart")
        learn_pace(db, KOKORO, "af_heart", 2_980, 1_361.0)  # the battle test's
        learned = pace(db, KOKORO, "af_heart")
        other = pace(db, KOKORO, "am_adam")
        learn_pace(db, KOKORO, "am_adam", 1_000, 60.0)
        fast = pace(db, KOKORO, "am_adam")
        learn_pace(db, KOKORO, "am_adam", 10, 60.0)
        slow = pace(db, KOKORO, "am_adam")
        learn_pace(db, KOKORO, "am_adam", 500, None)  # a length not read
        return first, learned, other, fast, slow, pace(db, KOKORO, "am_adam")

    first, learned, other, fast, slow, unread = run(body)
    assert first == other == FIRST_PACE == 120
    assert round(learned) == 131
    assert (fast, slow, unread) == (200, 80, 80)
