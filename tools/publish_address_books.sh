#!/bin/sh
# Commit and push finished address book texts to the `address-books` branch.
# Usage: tools/publish_address_books.sh data/address-books-branch
set -e
tools=$(cd "$(dirname "$0")" && pwd)
cd "$1"
[ "$(git branch --show-current)" = address-books ] || { echo "not the address-books branch"; exit 1; }
exec 8> "../$(basename "$PWD").index.lock"; flock 8  # nobody writes to the index meanwhile
rm -f index.tmp
# Left out on purpose, see LEFT_OUT in address_book_text.py. A run that started earlier may still list them.
rm -f digital.zlb.de/34039536_*
sed -i '/^digital\.zlb\.de\/34039536_/d' index.csv
big=$(find . -name '*.txt' -size +95M)
[ -z "$big" ] || { echo "too large for GitHub: $big"; exit 1; }
other=$(find . -type f ! -path './.git*' ! -name '*.txt' ! -name index.csv ! -name places.csv ! -name README.md)
[ -z "$other" ] || { echo "only text may be published: $other"; exit 1; }
villages=$tools/../data/lexicon/register-1939-names.txt  # not in the repository; without it, new books are listed without villages
[ -f "$villages" ] || villages=
python3 -I "$tools/address_book_places.py" . ${villages:+"$villages"}
git add -A
n=$(($(wc -l < index.csv) - 1))
git diff --cached --quiet || git commit -qm "Address book texts: $n books

Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>"
exec 8>&-
# Full names, because the release tag is called address-books too. This also sends what an earlier run could not.
[ "$(git rev-parse HEAD)" != "$(git rev-parse refs/remotes/origin/address-books)" ] || { echo "nothing new"; exit 0; }
git push -q origin refs/heads/address-books:refs/heads/address-books
echo "pushed: $n books"
