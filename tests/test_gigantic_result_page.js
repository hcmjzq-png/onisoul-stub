// Run by test_gigantic_scene_assets.py; no browser, packages or network needed.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const html = fs.readFileSync(process.argv[2], "utf8");
const fixture = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const nodes = {}, created = [], calls = [];
function node(tag) {
    const item = {tag, textContent: "", children: [], appendChild(child) { this.children.push(child); },
        removeChild(child) { this.children.splice(this.children.indexOf(child), 1); }};
    Object.defineProperty(item, "firstChild", {get() { return this.children[0] || null; }});
    Object.defineProperty(item, "innerHTML", {set() { throw new Error("unsafe innerHTML write"); }});
    return item;
}
for (const match of html.matchAll(/\bid="([^"]+)"/g)) { nodes[match[1]] = node("existing"); }
const document = {getElementById(id) { assert.ok(nodes[id], "unknown DOM id " + id); return nodes[id]; },
    createElement(tag) { created.push(tag); assert.ok(["tr", "td"].includes(tag)); return node(tag); }};
let callback;
const window = {parent: {unityProxy: {send(method, argv, cb) { calls.push(method); assert.equal(method, "load"); callback = cb; },
    close() { calls.push("close"); }}}, setTimeout() {}};
vm.runInNewContext(script, {window, document, isFinite, Object, Math});
assert.deepEqual(calls, ["load"]);
callback(fixture);
for (const key of ["schedule", "country", "punishPoint", "bonus"]) { assert.equal(nodes[key].textContent, fixture[key]); }
assert.equal(nodes.attackerRank.textContent, fixture.attackerRank.replace(/<br\s*\/?\s*>/gi, "\n"));
assert.equal(nodes.contributionRank.textContent, fixture.contributionRank.replace(/<br\s*\/?\s*>/gi, "\n"));
for (const key of ["attackerRankTitle", "contributionRankTitle", "chainRankTitle", "detail"]) {
    assert.equal(nodes[key].textContent, fixture.names[key]);
}
assert.match(nodes.countryRank.textContent, /第 2 名.*25%/);
assert.equal(nodes.luckyRows.children.length, 2);
assert.equal(nodes.luckyRows.children[0].children[1].textContent, "玩家甲");
const attack = '<img src=x onerror="alert(1)"><script>alert(2)</script>';
window.GiganticResult.render({schedule: attack, country: attack, bonus: attack, punishPoint: attack,
    attackerRank: attack + "<br />第二行", contributionRank: attack, chainCounts: [attack], chainPlayers: [attack],
    names: {attackerRankTitle: attack}, countryRank: -1, gainRatio: -1});
assert.equal(nodes.country.textContent, attack);
assert.equal(nodes.attackerRank.textContent, attack + "\n第二行");
assert.equal(nodes.attackerRankTitle.textContent, attack);
assert.equal(nodes.luckyRows.children[0].children[1].textContent, attack);
assert.equal(created.includes("img"), false);
assert.equal(created.includes("script"), false);
assert.match(nodes.countryRank.textContent, /暂无记录/);
window.GiganticResult.render(null);
assert.equal(nodes.luckyRows.children.length, 1);
assert.match(nodes.luckyRows.children[0].children[0].textContent, /暂无/);
window.GiganticResult.render({chainCounts: ["1", "2"], chainPlayers: ["甲"]});
assert.equal(nodes.luckyRows.children.length, 1);
window.GiganticResult.render({chainCounts: Array(600).fill("连锁"), chainPlayers: Array(600).fill("甲")});
assert.equal(nodes.luckyRows.children.length, 500);
nodes.close.onclick(); nodes.close.onclick();
assert.deepEqual(calls, ["load", "close"]);
// Standalone preview with no parent must remain useful and never send a request.
window.parent = window;
vm.runInNewContext(script, {window, document, isFinite, Object, Math});
assert.match(nodes.status.textContent, /暂无/);
console.log("Renderer fields, BrowserProxy load/close, XSS and empty/mismatched arrays: passed");
