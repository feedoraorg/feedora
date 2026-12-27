# SPDX-License-Identifier: AGPL-3.0-only

"""Answers read by their numbers (architecture §12, Checks): what the digest
and narration calls give back, whatever the model's habits."""

import pytest

from feedora.ai.tasks.answers import looping, numbered
from feedora.ai.tasks.text import first_sentence, plain


@pytest.mark.parametrize(
    ("output", "found"),
    [
        ("1: Un.\n2: Deux.\n3: Trois.", {1: "Un.", 2: "Deux.", 3: "Trois."}),
        # List marks, bold and headings before the number.
        ("- **1:** Un.\n## 2: Deux.\n* 3: Trois.", {1: "Un.", 2: "Deux.", 3: "Trois."}),
        # Run together on one line, split at the next number.
        ("1: Un. 2: Deux. 3: Trois.", {1: "Un.", 2: "Deux.", 3: "Trois."}),
        # A number answered twice keeps its first part; others go.
        ("1: Un.\n1: Encore.\n7: Non.\n3: Trois.", {1: "Un.", 3: "Trois."}),
        # Text before the first part, and a note after a dropped part, go.
        ("Voici :\n2: Deux.\n2: Bis.\nFin.", {2: "Deux."}),
        # A numbered list inside a part stays in it.
        ("1: Un\n1. point\n5. point", {1: "Un\n1. point\n5. point"}),
        ("<think>1: non</think>1: Un.", {1: "Un."}),
        # The data's label copied.
        ("Number: 1: Un.\n**Number: 2:** Deux.", {1: "Un.", 2: "Deux."}),
        # A list counting up inside a part, a decimal: no new part.
        ("1: Un\n1. a\n2. b\n3. c\n2: Deux", {1: "Un\n1. a\n2. b\n3. c", 2: "Deux"}),
        ("1: A\n2.5 million\n2: B", {1: "A\n2.5 million", 2: "B"}),
        # Without any colon, numbered lines are the parts.
        ("1. Un.\n2) Deux.\n3. Trois.", {1: "Un.", 2: "Deux.", 3: "Trois."}),
        # French typography: a no-break space (narrow or not) before the colon.
        (
            "1\u202f: Un.\n2\u00a0: Deux.\n3 : Trois.",
            {1: "Un.", 2: "Deux.", 3: "Trois."},
        ),
        ("1\u202f: Un. 2\u202f: Deux.", {1: "Un.", 2: "Deux."}),
        ("**1\u202f:**\u00a0Un.", {1: "Un."}),
        # "Part 2: …" mid-sentence is text, not the next part.
        (
            "1: Marvel\nThe film, Part 2: Secret Wars, opens.\n2: B",
            {1: "Marvel\nThe film, Part 2: Secret Wars, opens.", 2: "B"},
        ),
    ],
)
def test_an_answer_is_read_by_its_numbers(output, found):
    assert numbered(output, [1, 2, 3]) == found


def test_a_number_not_asked_ends_the_part_before_it():
    # Llama 3.1 8B, asked for 1 to 5, went on with four made-up stories.
    output = (
        "4: La loi passe.\n5: Le budget est voté.\nLe Sénat suit.\n"
        "6: L'UE taxe le plastique.\nUn texte inventé.\n**7:** La Fed agit."
    )
    assert numbered(output, [4, 5]) == {
        4: "La loi passe.",
        5: "Le budget est voté.\nLe Sénat suit.",
    }
    # An asked number after an unasked one starts its part again.
    assert numbered("1: A\n3: Non.\n2: B", [1, 2]) == {1: "A", 2: "B"}


@pytest.mark.parametrize(
    "line",
    ["2024: a record year.", "10:30 talks begin.", "9: far past the list.", "7. Do."],
)
def test_a_number_that_doesnt_count_on_stays_in_its_part(line):
    output = f"1: The rover lands.\n{line}\nIt goes on.\n2: B"
    assert numbered(output, [1, 2]) == {
        1: f"The rover lands.\n{line}\nIt goes on.",
        2: "B",
    }


def test_plain_text_keeps_no_markdown():
    text = (
        "## **La loi** passe\n- un *point*\n---\n> [Le Monde](https://x.example) `dit`"
    )
    assert plain(text) == "La loi passe\nun point\nLe Monde dit"
    assert plain("2 * 3 = 6, a_b") == "2 * 3 = 6, a_b"
    assert plain("2**10, my__var__x") == "2**10, my__var__x"


@pytest.mark.parametrize(
    ("text", "first"),
    [
        ("La loi passe. Elle entre en vigueur.", "La loi passe."),
        ("Les U.S. troops partent.", "Les U.S. troops partent."),
        ("Il a dit « oui ». « Non », dit-elle.", "Il a dit « oui »."),
        ("Prix : 3.5 %. 12 pays signent.", "Prix : 3.5 %."),
        ("中国发布。日本回应。", "中国发布。"),
        ("Dr. Smith arrived. He spoke.", "Dr. Smith arrived."),
        ("The U.S. President spoke. Then left.", "The U.S. President spoke."),
        (
            "J. Doe and No. 5 won on Jan. 5. Fans cheered.",
            "J. Doe and No. 5 won on Jan. 5.",
        ),
        ("Apple Inc. Reported a loss.", "Apple Inc. Reported a loss."),
        ("No stop at all", "No stop at all"),
        # A ! or ? after fewer than 3 words is part of a name.
        (
            "Godspeed You! Black Emperor headline a festival. Tickets sold out.",
            "Godspeed You! Black Emperor headline a festival.",
        ),
        (
            "Indiana secured the No. 1 seed. Ohio fell.",
            "Indiana secured the No. 1 seed.",
        ),
        ("Quoi? Le texte passe au Sénat. Puis…", "Quoi? Le texte passe au Sénat."),
    ],
)
def test_a_first_sentence_ends_where_another_begins(text, first):
    assert first_sentence(text) == first


def test_a_looping_answer_is_seen_on_its_third_repeat():
    line = "- Best deals [·](feedora:item/769)\n"
    assert not looping("1: a\n" + line * 2)
    assert looping("1: a\n" + line * 3)
    # The line being written doesn't count yet.
    assert not looping(line * 2 + line.strip())
    # Separators and short labels may repeat.
    assert not looping("---\na\n---\nb\n---\n**\n**\n**\nSources:\n" * 3)
