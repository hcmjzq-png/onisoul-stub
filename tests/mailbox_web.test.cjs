const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const root = path.resolve(__dirname, "../assets/pc/web/client");
const origin = "http://localhost:18080";
const location = {protocol: "http:", host: "localhost:18080"};
const source = (name) => fs.readFileSync(path.join(root, name), "utf8");
const load = (context, name) => vm.runInContext(source(name), context, {filename: name});

function host() {
    const listeners = {}, frames = {}, sent = [], received = [], opened = [];
    let lastStart, closed = 0;
    const document = {getElementById: (id) => frames[id]};
    const $ = (selector) => ({
        css() {},
        append(markup) {
            const id = /id='([^']+)'/.exec(markup)[1];
            lastStart = {id, url: /src='([^']+)'/.exec(markup)[1]};
            frames[id] = {contentWindow: {postMessage(data, target) { received.push([id, data, target]); }}};
        },
        remove() { delete frames[selector.slice(1)]; }
    });
    const window = {
        addEventListener(name, callback) { listeners[name] = callback; },
        open(url) { opened.push(url); },
        unityPlayerObject: {getUnity: () => ({SendMessage: (...args) => sent.push(args)})}
    };
    const context = vm.createContext({window, document, location, $, ONI_SOUL_REVISION: "30662010",
        jQuery: () => ({ready: (callback) => callback($)}),
        unityProxy: {begin() {}, end() { closed++; }}
    });
    load(context, "js/commontool.js");
    load(context, "js/app.js");
    return {
        context, sent, received, opened,
        last: () => lastStart,
        closed: () => closed,
        emit(payload, config = {}) {
            listeners.message({source: frames[lastStart.id]?.contentWindow, origin, data: JSON.stringify(payload), ...config});
        }
    };
}

test("original invitation help opens the current server's compatibility page", () => {
    const h = host();
    h.context.openURL("http://www.gwzol.com/event/tuijianma/index.html");
    assert.deepEqual(h.opened, ["/client/login/invitation.html"]);
    assert.match(source("login/invitation.html"), /好友特典码/);
});

test("shared parent routes every installed starter and preserves both payload conventions", () => {
    const h = host();
    const cases = [
        ["startBbs", '{"type":"bbs"}', "bbs_frame", "bbs"],
        ["startBbs", '{"type":"bbs","test":1}', "bbs_frame", "bbs"],
        ["startStrategy", "strategy", "strategy_frame", "strategy"],
        ["startStrategyMatch", "strategyMatch", "strategyMatch_frame", "strategymatch"],
        ["startSiege", "siege", "siege_frame", "siege"],
        ["startTreasure", "treasure", "treasure_frame", "treasure"],
        ["startBooster", "booster", "booster_frame", "booster"],
        ["startOnikuzi", "onikuzi", "onikuzi_frame", "onikuzi"],
        ["startReward", "reward", "reward_frame", "reward"],
        ["startRanking", "score", "ranking_frame", "ranking"],
        ["startRanking", "tenka", "ranking_frame", "ranking"]
    ];
    for (const [method, arg, frame, mode] of cases) {
        h.context[method](arg);
        assert.equal(h.last().id, frame);
        const objectName = h.context.getUnityGameObjectName(mode);
        h.emit({directly: 1, objectName, funcName: "request", str: "{\"a\":\"b,c\"}"});
        assert.deepEqual(h.sent.at(-1), [objectName, "request", '{"a":"b,c"}']);
        h.context.reseiveMessage("{\"legacy\":true}");
        assert.deepEqual(h.received.at(-1), [frame, '{"legacy":true}', origin]);
        h.emit({str: objectName + ",closeFrame,done,one,two"});
        assert.deepEqual(h.sent.at(-1), [objectName, "closeFrame", "done,one,two"]);
    }
    assert.equal(h.closed(), cases.length);
    h.context.startTitle("title");
    const count = h.sent.length;
    h.emit({str: "SomeObject,request,reply,demo"}, {origin: "https://outside.example"});
    assert.equal(h.sent.length, count);
});

test("parent requires current iframe and exact origin and restricts private mail commands", () => {
    const h = host(), mailbox = "__HTMLMailBoxMediatorObject__", mail = "__HTMLMailMediatorObject__";
    h.context.startMailBox("mailbox");
    assert.equal(h.last().url, "mailbox/mailbox.html?revision=30662010");
    const message = {directly: 1, objectName: mailbox, funcName: "getMailHeaders", str: "{}"};
    h.emit(message, {source: {}});
    h.emit(message, {origin: "http://localhost:9999"});
    h.emit(message, {origin: "null"});
    h.emit({...message, objectName: mail});
    h.emit({...message, objectName: "__HTMLBbsMediatorObject__"});
    h.emit({...message, funcName: "setDebug"});
    h.emit(null);
    assert.equal(h.sent.length, 0);
    h.emit(message);
    h.emit({str: mailbox + ",closeFrame,done,"});
    assert.deepEqual(h.sent, [[mailbox, "getMailHeaders", "{}"], [mailbox, "closeFrame", "done,"]]);
    assert.equal(h.closed(), 1);
    h.context.startMail("mail");
    assert.equal(h.last().url, "mail/mail.html?revision=30662010");
    h.emit({...message, objectName: mail});
    h.emit({...message, objectName: mail, funcName: "sendMails"});
    assert.deepEqual(h.sent.at(-1), [mail, "sendMails", "{}"]);
    assert.equal(h.sent.length, 3);
    h.context.startReward("reward");
    h.emit(message);
    assert.equal(h.sent.length, 3);
});

class Element {
    constructor(id) {
        this.id = id;
        this.children = [];
        this.style = {};
        this.className = this.textContent = this.value = "";
        this.attributes = {};
    }
    appendChild(child) { this.children.push(child); }
    get firstChild() { return this.children[0]; }
    removeChild(child) { this.children.splice(this.children.indexOf(child), 1); }
    setAttribute(name, value) { this.attributes[name] = value; }
    focus() {}
    set innerHTML(_) { assert.fail("private text must never be rendered as HTML"); }
}

function frame(shortcut = false) {
    const messages = [], timers = new Map(), listeners = {}, nodes = {};
    for (const [, id] of source("mailbox/mailbox.html").matchAll(/ id="([^"]+)"/g)) nodes[id] = new Element(id);
    nodes.draft.reset = () => { for (const tag of ["to", "subject", "body"]) nodes[tag].value = ""; };
    let index = 0;
    const parent = {postMessage(raw, target) {
        assert.equal(target, origin);
        const command = JSON.parse(raw);
        if (command.directly) {
            const args = JSON.parse(command.str);
            assert.ok(!Object.hasOwn(args, "token"));
            messages.push({object: command.objectName, method: command.funcName, key: args.func || args.callback, args});
        } else {
            const [object, method, key] = command.str.split(",");
            messages.push({object, method, key});
        }
    }};
    const window = {parent, addEventListener(type, listener) { listeners[type] = listener; }, confirm: () => true,
        setTimeout(callback) { timers.set(++index, callback); return index; }, clearTimeout(id) { timers.delete(id); }};
    const document = {createElement: (tag) => new Element(tag), getElementById: (id) => nodes[id]};
    const context = vm.createContext({window, document, parent, location: {...location,
        pathname: shortcut ? "/client/mail/mail.html" : "/client/mailbox/mailbox.html"}});
    load(context, "js/commontool.js");
    load(context, "mailbox/mailbox.js");
    return {messages, nodes,
        respond(command, reply, event = {}) {
            listeners.message({origin, source: parent, data: JSON.stringify({func: command.key, ...reply}), ...event});
        },
        timeout() { const [id, callback] = [...timers.entries()].at(-1); timers.delete(id); callback(); }
    };
}

test("page handles pagination, plain-text display, selection, and safe return", () => {
    const f = frame(), n = f.nodes, init = f.messages.shift();
    f.respond(init, {value: {myname: "伪造"}}, {origin: "https://outside.example"});
    f.respond(init, {value: {myname: "伪造"}}, {source: {}});
    assert.equal(n.identity.textContent, "");
    f.respond(init, {value: {myname: '<img src="bad">'}});
    assert.equal(n.identity.textContent, '<img src="bad">');
    const request = f.messages.shift();
    assert.deepEqual([request.args.status, request.args.start, request.args.end], ["inbox", 0, 11]);
    const safe = '<b onclick="bad()">正文</b>';
    f.respond(request, {totalCount: 20, mailHeaders: {"m-a": {subject: "旧件", createdTime: 1},
        "m-b": {subject: safe, from: "来信人", createdTime: 2, time: "08:30", read: false}}});
    const top = n.messages.children[0];
    assert.equal(top.children[1].children[0].textContent, safe);
    top.children[1].onclick();
    const body = f.messages.shift();
    assert.equal(body.args.mailId, "m-b");
    f.respond(body, {body: safe});
    assert.equal(n["letter-body"].textContent, safe);
    n["select-all"].onclick();
    n.delete.onclick();
    const del = f.messages.shift();
    assert.deepEqual(del.args.mailIds, ["m-b", "m-a"]);
    f.respond(del, {});
    const reload = f.messages.shift();
    f.respond(reload, {totalCount: 13, mailHeaders: {}});
    n.next.onclick();
    assert.equal(f.messages.shift().args.start, 12);
    const pending = f.messages.at(-1);
    assert.equal(pending, undefined);
    f.timeout();
    n.close.onclick();
    assert.equal(f.messages.shift().method, "closeFrame");
});

test("shortcut prefills recipient and relays stable retry and partial failures", () => {
    const f = frame(true), n = f.nodes;
    f.respond(f.messages.shift(), {value: {addressAssign: "乙方"}});
    assert.equal(n.to.value, "乙方");
    n.to.value += "，不存在，乙方";
    n.subject.value = "测试：逗号,原文";
    n.body.value = "第一行\n第二行";
    n.draft.onsubmit();
    const first = f.messages.shift();
    assert.deepEqual(first.args.to.slice(0, 2), ["乙方", "不存在"]);
    assert.match(first.args.to[2], /^@onisoul-mail-op:[0-9a-f]{32}$/);
    assert.equal(first.object, "__HTMLMailMediatorObject__");
    n.draft.onsubmit();
    assert.equal(f.messages.length, 0);
    f.timeout();
    n.draft.onsubmit();
    const retry = f.messages.shift();
    assert.equal(retry.args.to[2], first.args.to[2]);
    assert.notEqual(retry.key, first.key);
    f.respond(first, {}); // A delayed acknowledgement from the previous attempt.
    assert.equal(n.send.disabled, true);
    f.respond(retry, {error: "none", fails: {"不存在": "找不到该角色"}});
    assert.equal(n.to.value, "不存在");
    assert.match(n.notice.textContent, /已送达 1 位收件人/);
    assert.equal(n.body.value, "第一行\n第二行");
    n.close.onclick();
    assert.equal(f.messages.shift().method, "closeFrame");
});
