"""Random reading scripts of a given length for voice training."""

from __future__ import annotations

import random

from .models import Script

_MIN_SECONDS = 10
_MAX_SECONDS = 30
_WORDS_PER_SECOND = 2.5

_SCRIPT_BANK = [
    "The quiet river wound through the old valley at dawn.",
    "She placed the copper kettle on the stone hearth.",
    "A sudden gust lifted the linen from the washing line.",
    "Through the open window came the scent of rain.",
    "The cat slept in a patch of warm sunlight.",
    "He lit the oil lamp and opened the ledger.",
    "Moss grew thick on the north side of the wall.",
    "The train passed with a low steady rumble.",
    "She tucked a loose strand of hair behind her ear.",
    "A single crow called from the bare branch.",
    "The porch swing creaked under the weight of years.",
    "Old books filled the shelves from floor to ceiling.",
    "He wound the pocket watch and set it on the sill.",
    "The kettle began to sing before the water boiled.",
    "Rain tapped on the roof in a slow steady rhythm.",
    "A fox crossed the field at the edge of the wood.",
    "She stirred the soup with a wooden spoon.",
    "The garden gate hung loose on its rusty hinge.",
    "Moonlight silvered the surface of the pond.",
    "He read the letter twice before putting it down.",
    "The baker pulled a golden loaf from the oven.",
    "A cool breeze moved through the tall grass.",
    "The clock struck nine and the house went still.",
    "She wrapped the parcel in brown paper and string.",
    "A small boat rocked gently at the pier.",
    "The attic smelled of cedar and old paper.",
    "He poured tea into a chipped ceramic cup.",
    "Vines crept up the brick wall in slow silence.",
    "The fire popped and sent sparks up the chimney.",
    "She folded the quilt and laid it on the chest.",
    "A distant bell marked the passing of the hour.",
    "The path wound up through the pine trees.",
    "He mended the fence with wire and wooden posts.",
    "She lit a candle and waited for the dark.",
    "The stream babbled over smooth grey stones.",
    "A sparrow landed on the windowsill.",
    "The mill wheel turned with a slow heavy creak.",
    "He buttoned his coat and stepped into the cold.",
    "She hung the lantern on the gatepost.",
    "The orchard trees were heavy with ripe fruit.",
    "A moth beat its wings against the glass.",
    "He saddled the horse in the early light.",
    "She stacked the plates and wiped the table clean.",
    "The village church bell rang twice.",
    "A hare darted across the meadow at dusk.",
    "He wound the string around the spool.",
    "She opened the shutters to let the air in.",
    "The harbor held a dozen small boats at low tide.",
    "A cold front moved in from the north.",
    "He sharpened the blade on a wet stone.",
    "She swept the floor with a straw broom.",
    "The firelight danced on the plaster walls.",
    "A nightingale sang from the thicket.",
    "He filled the bucket from the cold spring.",
    "She mended the net with careful even stitches.",
    "The wind combed through the barley field.",
    "He tied the sack with a square knot.",
    "She stirred the embers until they glowed red.",
    "The postman left a bundle of letters by the door.",
    "A willow trailed its branches in the water.",
    "He nailed the shutter back to the frame.",
    "She walked the lane with a basket on her arm.",
    "The tide went out and left the rocks bare.",
    "A bee hummed among the clover blooms.",
    "He raked the leaves into a neat heap.",
    "She brushed the dust from the mirror.",
    "The cabin stood alone at the edge of the pine wood.",
    "A cold rain blurred the glass of the window.",
    "He stoked the fire with a split log.",
    "She hung the washing out to dry in the sun.",
    "The owl hooted once from the hollow tree.",
]


def random_script(seconds: float = 15, *, rng: random.Random | None = None) -> Script:
    """Build a reading script whose spoken length is near *seconds* (10 to 30 s).

    Different sentences are combined until the estimate (2.5 words per second) is
    near *seconds*. Returns a :class:`Script`.
    """
    if not isinstance(seconds, (int, float)) or isinstance(seconds, bool):
        raise ValueError("seconds must be a number between 10 and 30")
    if not _MIN_SECONDS <= seconds <= _MAX_SECONDS:
        raise ValueError("seconds must be a number between 10 and 30")
    rng = rng if rng is not None else random.Random()

    target_words = _WORDS_PER_SECOND * seconds
    chosen: list[str] = []
    words = 0
    sentences = _SCRIPT_BANK[:]
    rng.shuffle(sentences)
    index = 0
    while words < target_words and index < len(sentences):
        sentence = sentences[index]
        index += 1
        chosen.append(sentence)
        words += len(sentence.split())

    text = " ".join(chosen)
    estimated_seconds = words / _WORDS_PER_SECOND
    return Script(text=text, estimated_seconds=estimated_seconds)
