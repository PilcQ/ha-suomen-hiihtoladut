"""HTML of the sources never reaches the user."""

from __future__ import annotations

import pytest

from custom_components.hiihtoladut.providers import Trail
from custom_components.hiihtoladut.providers.text import plain_text

# The notes of Kajaani's stored snow trail on 1 January 2027.
KAJAANI = (
    'Vapaaehtoinen latumaksu e-passi ja Kajaani-info nimellä "säilölumilatu".\n'
    'Vapaaehtoinen latumaksu </br><a href="https://verkkokauppa.kajaani.fi/tuote/latumaksu/" '
    'target="_blank">verkkokaupassa</a>'
)
KAJAANI_TEXT = (
    'Vapaaehtoinen latumaksu e-passi ja Kajaani-info nimellä "säilölumilatu".\n'
    "Vapaaehtoinen latumaksu\nverkkokaupassa (https://verkkokauppa.kajaani.fi/tuote/latumaksu/)"
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (KAJAANI, KAJAANI_TEXT),
        ("<p>Latu &amp; lumi</p><p>5&nbsp;km</p>", "Latu & lumi\n5 km"),
        ("<ul><li>yksi</li><li><b>kaksi</b></li></ul>", "yksi\nkaksi"),
        ('<a href="https://a.fi">https://a.fi</a>', "https://a.fi"),
        ('<a href="https://a.fi"></a>', "https://a.fi"),
        ('<a href="javascript:alert(1)">tästä</a>', "tästä"),
        ('<a href="https://a.fi">kesken', "kesken (https://a.fi)"),
        ("<style>p{}</style><script>x()</script>auki", "auki"),
        ("Pakkasta < 5 astetta & tuulta", "Pakkasta < 5 astetta & tuulta"),
        ("Tavallinen teksti.", "Tavallinen teksti."),
        ("<br/>", None),
        (None, None),
    ],
)
def test_plain_text(value: str | None, expected: str | None) -> None:
    assert plain_text(value) == expected
    assert plain_text(expected) == expected  # saved data is cleaned again when it is read


def test_every_text_of_a_trail_is_cleaned() -> None:
    trail = Trail(
        "t",
        "Latu &amp; polku",
        condition="<b>Hyvä</b>",
        notes=KAJAANI,
        extra={"description": "a<br>b", "segments": 3},
    )
    assert (trail.name, trail.condition, trail.notes) == ("Latu & polku", "Hyvä", KAJAANI_TEXT)
    assert trail.extra == {"description": "a\nb", "segments": 3}
