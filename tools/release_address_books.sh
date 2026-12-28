#!/bin/sh
# Offer the published address book texts as one download, or renew it.
# Usage: tools/release_address_books.sh data/address-books-branch
# Packs only what is already pushed to the `address-books` branch.
set -e
here=$(pwd)
cd "$1"
git fetch -q origin refs/heads/address-books:refs/remotes/origin/address-books
commit=$(git rev-parse refs/remotes/origin/address-books)
out=$(mktemp -d "$here/data/address-books-release.XXXXXX")
trap 'rm -r "$out"' EXIT
git show "$commit:index.csv" > "$out/index.csv"
if cut -d, -f2 "$out/index.csv" | grep -i '^"\?potsdam'; then echo "Potsdam must not be published"; exit 1; fi
if grep "34039536_" "$out/index.csv"; then echo "this book was left out on purpose"; exit 1; fi
git archive --format=zip --prefix=address-books/ -o "$out/address-books.zip" "$commit"
[ "$(stat -c %s "$out/address-books.zip")" -lt 2147483648 ] || { echo "over GitHub's limit of 2 GB: split it"; exit 1; }
python3 -I -c 'import sys, zipfile; sys.exit(zipfile.ZipFile(sys.argv[1]).testzip() is not None)' "$out/address-books.zip"
small=$(python3 -I "$here/tools/small_address_books.py" "$out/address-books.zip" "$out/address-books-small.zip")
python3 -I -c 'import sys, zipfile; sys.exit(zipfile.ZipFile(sys.argv[1]).testzip() is not None)' "$out/address-books-small.zip"
n=$(python3 -I -c 'import csv, sys; print(len(list(csv.DictReader(open(sys.argv[1])))))' "$out/index.csv")
notes="Plain text of $n historical German-language address books, made by text recognition or taken from the libraries. Expect errors, above all in Fraktur books.

- \`index.csv\` lists every book with title, year and source. Look here first.
- \`address-books-small.zip\` holds one edition per place, the one nearest 1938 ($small books). Enough for most uses.
- \`address-books.zip\` holds all editions. People move, and each edition has other recognition errors.

Single books are on the [address-books branch](https://github.com/boredland/open-nzs/tree/address-books). The scans belong to the libraries named in the list; please cite them. State: $(date +%F), commit $commit."
gh release view address-books > /dev/null 2>&1 ||
	gh release create address-books --target "$commit" --title "Address book texts" --notes "$notes"
gh release upload address-books "$out/address-books-small.zip" "$out/address-books.zip" "$out/index.csv" --clobber
gh release edit address-books --notes "$notes" > /dev/null
echo "released: $n books"
