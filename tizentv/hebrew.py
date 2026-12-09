"""תצוגת עברית בטרמינל בלי תמיכת BiDi (Termux).

Termux מציג טקסט משמאל לימין בלבד, ולכן עברית נראית הפוכה על המסך.
שני מצבי תצוגה:

- talkback (ברירת מחדל): הטקסט נשאר בסדר לוגי. TalkBack קורא נכון,
  אבל על המסך העברית נראית הפוכה.
- screen: הטקסט הופך לסדר חזותי עם python-bidi, קריא על המסך.
  במצב זה TalkBack יקרא את האותיות בסדר הפוך, לכן הוא מיועד
  למי שקורא מהמסך ולא משתמש ב-TalkBack באותו רגע.

המצב נשמר בהגדרות הכלי ומוחלף מתפריט (אפשרות 11).
"""

import shutil
import textwrap

try:
    from bidi.algorithm import get_display
except ImportError:  # python-bidi לא מותקן - נשארים בסדר לוגי
    get_display = None

_MODE = "talkback"


def set_mode(mode):
    global _MODE
    if mode in ("screen", "talkback"):
        _MODE = mode


def get_mode():
    return _MODE


def available():
    """True אם python-bidi מותקן ומצב screen אפשרי."""
    return get_display is not None


def disp(text):
    """מחזיר את הטקסט מוכן להדפסה בהתאם למצב התצוגה הנוכחי."""
    if not text or _MODE != "screen" or get_display is None:
        return text
    width = max(shutil.get_terminal_size((58, 24)).columns - 2, 30)
    out = []
    for line in str(text).split("\n"):
        if not line:
            out.append("")
            continue
        wrapped = textwrap.wrap(
            line, width=width, break_long_words=False, break_on_hyphens=False
        ) or [line]
        out.extend(get_display(w) for w in wrapped)
    return "\n".join(out)
