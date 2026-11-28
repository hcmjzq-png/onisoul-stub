/* The PC mediator owns the session and sends all four RPCs. */
(function () {
    "use strict";
    var doc = document, parentWindow = window.parent, origin = getURI();
    var shortcut = /\/mail\/mail\.html$/.test(location.pathname);
    var bridge = getUnityGameObjectName(shortcut ? "mail" : "mailbox");
    var tabs = ["inbox", "unread", "sent"], status = "inbox", start = 0, total = 0, pageSize = 12;
    var rows = [], opened = "", pending = null, sequence = 0, draftIntent = null;
    var owns = Object.prototype.hasOwnProperty;

    function node(id) { return doc.getElementById(id); }
    function write(target, value) { target.textContent = value == null ? "" : String(value); }
    function clear(target) { while (target.firstChild) { target.removeChild(target.firstChild); } }
    function make(tag, style, value) {
        var el = doc.createElement(tag);
        if (style) { el.className = style; }
        write(el, value);
        return el;
    }
    function tell(message, bad) {
        var notice = node("notice");
        notice.className = "notice" + (bad ? " problem" : "");
        write(notice, message);
    }
    function connected() { return origin && parentWindow !== window; }
    function selected() {
        var ids = [];
        for (var i = 0; i < rows.length; i++) { if (rows[i].check.checked) { ids.push(rows[i].id); } }
        return ids;
    }
    function controls() {
        var busy = !!pending || !connected(), count = selected().length;
        for (var i = 0; i < tabs.length; i++) {
            var tab = node(tabs[i]);
            tab.disabled = busy;
            tab.className = tabs[i] === status ? "active" : "";
            tab.setAttribute("aria-pressed", tabs[i] === status ? "true" : "false");
        }
        for (i = 0; i < rows.length; i++) {
            rows[i].check.disabled = busy;
            rows[i].button.disabled = busy;
        }
        node("compose").disabled = busy;
        node("delete").disabled = busy || !count;
        node("select-all").disabled = busy || !rows.length;
        write(node("select-all"), count && count === rows.length ? "取消全选" : "全选本页");
        node("previous").disabled = busy || start === 0;
        node("next").disabled = busy || start + pageSize >= total;
        node("close").disabled = !!pending;
        node("send").disabled = busy;
        node("cancel").disabled = !!pending;
        node("to").disabled = !!pending;
        node("subject").disabled = !!pending;
        node("body").disabled = !!pending;
    }

    function request(method, data, done) {
        if (!connected() || pending) { return; }
        var key = "mail" + (new Date().getTime()) + "_" + (++sequence);
        pending = {key: key, done: done, timer: window.setTimeout(function () {
            pending = null;
            controls();
            tell(method === "sendMails" ? "尚未收到发送结果。可用原内容重试。" : "未收到游戏回执，请重试。", true);
        }, 20000)};
        controls();
        if (method === "request") {
            postMessageToParent(bridge, method, key, "");
        } else {
            data[method === "sendMails" ? "callback" : "func"] = key;
            postMessageToParentDirect(bridge, method, JSON.stringify(data));
        }
    }

    function receive(event) {
        if (event.source !== parentWindow) { return; }
        sendMessageData(event, function (data) {
            if (typeof data !== "string" || !pending) { return; }
            var reply;
            try { reply = JSON.parse(data); } catch (error) { return; }
            if (!reply || reply.func !== pending.key) { return; }
            var done = pending.done;
            window.clearTimeout(pending.timer);
            pending = null;
            controls();
            if (reply.succeeded === false || (reply.error && reply.error !== "none")) {
                tell(reply.message || reply.errormsg || "私信操作未完成。", true);
                return;
            }
            done(reply);
        });
    }

    function peer(header) {
        if (status !== "sent") { return "来自 " + (header.from || ""); }
        return "发给 " + (header.to && header.to.join ? header.to.join("、") : "");
    }
    function resetLetter() {
        opened = "";
        write(node("letter-topic"), "私信正文");
        write(node("letter-info"), "");
        write(node("letter-body"), "选择一封私信查看内容。");
    }
    function markRows() {
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i];
            row.element.className = "mail" + (row.read ? "" : " unread") + (row.id === opened ? " open" : "");
        }
    }
    function draw(id, header) {
        var entry = make("li", "mail"), check = make("input"), button = make("button");
        check.type = "checkbox";
        check.setAttribute("aria-label", "选中私信 " + (header.subject || ""));
        check.onchange = controls;
        button.type = "button";
        button.appendChild(make("span", "mail-topic", header.subject || "（无主题）"));
        button.appendChild(make("span", "mail-meta", peer(header) + "　" + (header.time || "")));
        button.onclick = function () { read(id, header); };
        entry.appendChild(check);
        entry.appendChild(button);
        node("messages").appendChild(entry);
        rows.push({id: id, read: header.read === true, check: check, button: button, element: entry});
    }

    function loadPage(offset, notice) {
        request("getMailHeaders", {status: status, start: offset, end: offset + pageSize - 1}, function (reply) {
            var headers = reply.mailHeaders || {}, ids = [];
            total = Number(reply.totalCount) || 0;
            if (offset > 0 && offset >= total) {
                loadPage(Math.max(0, Math.floor((total - 1) / pageSize) * pageSize), notice);
                return;
            }
            start = offset;
            for (var id in headers) { if (owns.call(headers, id) && headers[id]) { ids.push(id); } }
            ids.sort(function (a, b) {
                return Number(headers[b].createdTime) - Number(headers[a].createdTime) || (a < b ? 1 : a > b ? -1 : 0);
            });
            clear(node("messages"));
            rows = [];
            for (var i = 0; i < ids.length; i++) { draw(ids[i], headers[ids[i]]); }
            if (!rows.length) { node("messages").appendChild(make("li", "empty", "这里还没有私信。")); }
            write(node("page"), total ? (Math.floor(start / pageSize) + 1) + " / " + Math.ceil(total / pageSize) + " 页 · " + total + " 封" : "0 封");
            markRows();
            controls();
            tell(notice || "");
        });
    }
    function read(id, header) {
        request("getMailBody", {status: status, mailId: id}, function (reply) {
            opened = id;
            node("draft").style.display = "none";
            node("letter").style.display = "block";
            write(node("letter-topic"), reply.subject || header.subject || "（无主题）");
            write(node("letter-info"), peer(header) + "　" + (header.time || ""));
            write(node("letter-body"), reply.body);
            for (var i = 0; i < rows.length; i++) { if (rows[i].id === id) { rows[i].read = true; } }
            markRows();
            if (status === "unread") { loadPage(start); }
            else { tell(""); }
        });
    }
    function switchTo(tab, notice) {
        status = tab;
        resetLetter();
        controls();
        loadPage(0, notice);
    }
    function showDraft() {
        node("letter").style.display = "none";
        node("draft").style.display = "block";
        node("to").focus();
        tell("");
    }
    function nonce() {
        var out = (new Date().getTime()).toString(16);
        while (out.length < 32) { out += Math.floor(Math.random() * 16).toString(16); }
        return out;
    }
    function send(event) {
        if (event && event.preventDefault) { event.preventDefault(); }
        if (pending || !connected()) { return false; }
        var pieces = node("to").value.split(/[,，、;；\r\n]+/), names = [], i;
        var subject = node("subject").value, body = node("body").value;
        for (i = 0; i < pieces.length; i++) {
            var name = pieces[i].replace(/^\s+|\s+$/g, "");
            if (name && (name.length > 64 || name.indexOf("@onisoul-mail-op:") === 0)) {
                tell("请检查收件人的角色名。", true);
                return false;
            }
            if (name && names.indexOf(name) < 0) { names.push(name); }
        }
        if (!names.length || names.length > 8 || !/\S/.test(subject) || subject.length > 80 || !/\S/.test(body) || body.length > 2000) {
            tell("请填写 1～8 位收件人、1～80 字的主题和 1～2000 字的正文。", true);
            return false;
        }
        var fingerprint = JSON.stringify([names, subject, body]);
        if (!draftIntent || draftIntent.fingerprint !== fingerprint) {
            draftIntent = {id: nonce(), fingerprint: fingerprint};
        }
        tell("正在发送…");
        request("sendMails", {to: names.concat("@onisoul-mail-op:" + draftIntent.id), subject: subject, body: body}, function (reply) {
            var failed = reply.fails || {}, messages = [], retry = [];
            for (var label in failed) {
                if (owns.call(failed, label)) { retry.push(label); messages.push(label + "：" + failed[label]); }
            }
            draftIntent = null;
            if (messages.length) {
                node("to").value = retry.join("，");
                var sent = names.length - retry.length;
                tell((sent > 0 ? "已送达 " + sent + " 位收件人，以下人员发送失败：" : "发送失败：") + "\n" + messages.join("\n"), true);
            } else {
                node("draft").reset();
                if (shortcut) { tell("私信已发送。"); }
                else { hideDraft(); switchTo("sent", "私信已发送。"); }
            }
        });
        return false;
    }
    function hideDraft() {
        node("draft").style.display = "none";
        node("letter").style.display = "block";
    }
    function close() {
        if (!connected()) { tell("请从游戏内打开秘书箱。", true); return; }
        if (!pending) { postMessageToParent(bridge, "closeFrame", "done", ""); }
    }

    for (var i = 0; i < tabs.length; i++) {
        node(tabs[i]).onclick = function () { switchTo(this.id); };
    }
    node("previous").onclick = function () { loadPage(Math.max(0, start - pageSize)); };
    node("next").onclick = function () { loadPage(start + pageSize); };
    node("select-all").onclick = function () {
        var check = selected().length !== rows.length;
        for (var j = 0; j < rows.length; j++) { rows[j].check.checked = check; }
        controls();
    };
    node("delete").onclick = function () {
        var ids = selected();
        if (ids.length && window.confirm("从当前列表移除所选的 " + ids.length + " 封私信？")) {
            request("deleteMails", {status: status, mailIds: ids}, function () {
                if (ids.indexOf(opened) >= 0) { resetLetter(); }
                loadPage(start, "已刷新私信列表。");
            });
        }
    };
    node("compose").onclick = showDraft;
    node("draft").onsubmit = send;
    node("close").onclick = close;
    node("cancel").onclick = shortcut ? close : hideDraft;
    if (shortcut) {
        node("desk").className += " shortcut";
        node("listing").style.display = "none";
        write(node("title"), "写信");
        showDraft();
    }
    controls();
    if (!connected()) { tell("请从游戏内打开秘书箱。", true); return; }
    var listener = new ListenerRegister();
    listener.register("message", receive);
    request("request", {}, function (reply) {
        var info = reply.value || {};
        write(node("identity"), info.myname || info.from || "");
        if (shortcut) { node("to").value = info.addressAssign || info.to || ""; }
        else { loadPage(0); }
    });
}());
