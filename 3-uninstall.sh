#!/bin/sh
# הסרה מלאה של הכלי מהטלפון. לא נוגע בטלוויזיה ולא באפליקציות שהותקנו.
echo "מסיר את כלי Tizen מהטלפון..."
rm -f "$PREFIX/bin/tizentv"
rm -rf "$HOME/.tizen-tv-termux"
rm -rf "$HOME/.tizen-tv-tool"
echo "הכלי הוסר מהטלפון."
