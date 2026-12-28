import assert from "node:assert/strict";
import { test } from "node:test";
import { find, parse, wide } from "../../website/public/books/find.js";

const rows = parse(`place,year,title,note
Berlin,1938,Berlin/Adressbuch 1938,
Köln,1935,"Köln/Adressbuch 1935, ""klein""",misread
Halle (Saale),1938,Halle (Saale)/Adressbuch 1938,
Landkreis Köslin-Bublitz,1939,Landkreis Köslin-Bublitz/Adressbuch 1939,
Köslin,1930,Köslin/Adressbuch 1930,
Deutsches Reich,1935,Deutsches Reich/Reichstelefonbuch 1935,
`);
const places = (q) => { const { same, near } = find(rows, q); return [same.map((r) => r.place), near.map((r) => r.place)]; };

test("the list of address books is read and searched by address", () => {
	assert.equal(rows.length, 6);
	assert.equal(rows[1].title, 'Köln/Adressbuch 1935, "klein"');
	assert.deepEqual(places("Berlin"), [["Berlin"], []]);
	for (const q of ["Koeln", "köln-Deutz", "Köln, Hohe Str. 5", "Hohe Str. 5, Köln"]) assert.deepEqual(places(q), [["Köln"], []], q);
	assert.deepEqual(places("Halle a. d. S."), [[], ["Halle (Saale)"]]);
	assert.deepEqual(places("Köslin"), [["Köslin"], ["Landkreis Köslin-Bublitz"]]);
	for (const q of ["", "Ulm", "a", "Deutsches Reich"]) assert.deepEqual(places(q), [[], []], q);
	assert.deepEqual(rows.filter(wide).map((r) => r.place), ["Deutsches Reich"]);
});
