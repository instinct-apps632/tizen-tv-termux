#!/bin/sh
# התקנת כלי Tizen לטלוויזיה - גרסה v1.3.5
# הרצה: curl -sL https://raw.githubusercontent.com/instinct-apps632/tizen-tv-termux/v1.3.5/termux-setup.sh | bash
set -e

VERSION="v1.3.5"
REPO="https://github.com/instinct-apps632/tizen-tv-termux.git"
BASE="$HOME/.tizen-tv-termux"

echo "מתקין חבילות נדרשות (python, git, openssl)..."
pkg update -y
pkg install -y python git openssl

echo "מתקין חבילת python-bidi (לתצוגת עברית בסדר הנכון על המסך)..."
pip install --quiet python-bidi || echo "אזהרה: python-bidi לא הותקן. התצוגה תישאר מתאימה ל-TalkBack."

echo "מבקש גישה לאחסון הטלפון (כדי למצוא קבצי WGT שהורדו)..."
termux-setup-storage || true

mkdir -p "$BASE/versions"

if [ -d "$BASE/versions/$VERSION" ]; then
    echo "גרסה $VERSION כבר קיימת, משתמש בה."
else
    echo "מוריד את הכלי, גרסה $VERSION..."
    # הורדה לתיקייה זמנית: אם משהו נכשל, גרסה קודמת לא נפגעת
    TMPDIR_CLONE="$BASE/versions/.tmp-$VERSION"
    rm -rf "$TMPDIR_CLONE"
    git clone --depth 1 --branch "$VERSION" "$REPO" "$TMPDIR_CLONE"
    mv "$TMPDIR_CLONE" "$BASE/versions/$VERSION"
fi

rm -f "$BASE/current"
ln -s "$BASE/versions/$VERSION" "$BASE/current"

# קיצור הפעלה: tizentv
mkdir -p "$PREFIX/bin"
printf '#!/bin/sh\nexec python "$HOME/.tizen-tv-termux/current/tizentv/cli.py" "$@"\n' > "$PREFIX/bin/tizentv"
chmod +x "$PREFIX/bin/tizentv"

echo ""
echo "ההתקנה הסתיימה. מפעיל את הכלי..."
echo "בפעם הבאה מספיק לכתוב: tizentv"
echo ""
exec python "$BASE/current/tizentv/cli.py" < /dev/tty
