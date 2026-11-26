"""Reversible OFFLINE source patch for the original PC WebApiClient.cs.

This emits C# source for review/rebuild; it never opens a DLL or unity3d file.
The local errorReason alias exists only AFTER GameRestarter's wire filter and
only in a cloned callback table, so legacy callback cleanup still executes.
Installation/rebuilding the running client is a separate, unperformed action.
"""
from __future__ import annotations

import argparse
from pathlib import Path

ORIGINAL = '''\t\t\t\ttry
\t\t\t\t{
\t\t\t\t\tparam.responder_(result);
\t\t\t\t}
\t\t\t\tcatch
\t\t\t\t{
\t\t\t\t\terrorNotifer_(param.api_, "exception error : " + www3.text);
\t\t\t\t}'''

RECOVERABLE = '''\t\t\t\t// ONI_RECOVERABLE_BEGIN: after the native errorFilter_, before callback.
\t\t\t\tHashtable oniReply = result as Hashtable;
\t\t\t\tbool oniRecoverable = oniReply != null && !oniReply.ContainsKey("errorReason")
\t\t\t\t\t&& oniReply["succeeded"] is bool && !(bool)oniReply["succeeded"]
\t\t\t\t\t&& oniReply["recoverable"] is bool && (bool)oniReply["recoverable"];
\t\t\t\tif (oniRecoverable)
\t\t\t\t{
\t\t\t\t\tstring oniMessage = oniReply["message"] as string;
\t\t\t\t\tif (string.IsNullOrEmpty(oniMessage)) oniMessage = "操作未完成，请刷新后重试。";
\t\t\t\t\tDebug.LogWarning((object)("Recoverable WebAPI " + param.api_ + ": " + oniMessage));
\t\t\t\t\tHashtable oniLocal = (Hashtable)oniReply.Clone();
\t\t\t\t\toniLocal["errorReason"] = oniMessage;
\t\t\t\t\ttry { param.responder_(oniLocal); }
\t\t\t\t\tcatch (Exception oniError) { Debug.LogWarning((object)("Recoverable callback: " + oniError.Message)); }
\t\t\t\t\ttry
\t\t\t\t\t{
\t\t\t\t\t\tHashtable oniDialog = new Hashtable { { "DirectMessage", oniMessage } };
\t\t\t\t\t\tServiceLocator<WindowController>.Instance.createMessageWindow(
\t\t\t\t\t\t\tMessageWindow.MessageWindowSize.s, MessageWindow.MessageWindowType.c,
\t\t\t\t\t\t\toniDialog, true, false, false, null);
\t\t\t\t\t}
\t\t\t\t\tcatch (Exception oniError) { Debug.LogWarning((object)("Recoverable dialog: " + oniError.Message)); }
\t\t\t\t}
\t\t\t\telse
\t\t\t\t{
''' + "\n".join("\t" + line for line in ORIGINAL.splitlines()) + '''
\t\t\t\t}
\t\t\t\t// ONI_RECOVERABLE_END'''

MISSION_ORIGINAL = "getProgressStatus(key)?.callbackChangeStatus(hashtable3, rewardHash, toInboxHash);"
MISSION_PATCHED = ("getProgressStatus(key)?.callbackChangeStatus(hashtable3, rewardHash, "
                   'hashtable3.ContainsKey("toInbox") ? (Hashtable)hashtable3["toInbox"] : toInboxHash);')


def transform(source: str, *, revert: bool = False) -> str:
    """Fail closed on an unknown baseline, duplicated hook or partial patch."""
    newline = "\r\n" if "\r\n" in source else "\n"
    text = source.replace("\r\n", "\n")
    if "public class PoliticMissionProgressList" in text:
        # The original batch callback forwards the SAME top-level overflow to
        # every mission. Per-mission delivery avoids subtracting another
        # mission's overflow from the current mission's HUD reward delta.
        old, new = (MISSION_PATCHED, MISSION_ORIGINAL) if revert else (MISSION_ORIGINAL, MISSION_PATCHED)
        if text.count(old) != 1 or text.count(new) != 0:
            raise ValueError("unexpected or already transformed mission callback")
        return text.replace(old, new, 1).replace("\n", newline)
    if text.count("private IEnumerator _httpCall(Parameter param)") != 1:
        raise ValueError("unexpected WebApiClient baseline")
    old, new = (RECOVERABLE, ORIGINAL) if revert else (ORIGINAL, RECOVERABLE)
    if (text.count(old) != 1 or (not revert and "ONI_RECOVERABLE_" in text)
            or (revert and text.count("ONI_RECOVERABLE_BEGIN") != 1)):
        raise ValueError("unexpected or already transformed callback dispatch")
    site = text.index(old)
    start = text.index("private IEnumerator _httpCall(Parameter param)")
    end = text.index("public bool CheckExceedTimes(object result)", start)
    if not start < site < end or text.index("errorFilter_(result)", start) > site:
        raise ValueError("callback hook must follow the native fatal filter")
    return text.replace(old, new, 1).replace("\n", newline)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--revert", action="store_true")
    args = parser.parse_args()
    if args.input.suffix.lower() != ".cs" or args.output.suffix.lower() != ".cs":
        parser.error("only offline .cs sources are accepted")
    if args.output.exists() or args.output.resolve() == args.input.resolve():
        parser.error("output must be a new source file")
    # Never write into the existing runtime, even if accidentally requested.
    if any(part.lower() in {"onisoul-local", "oni-soul"} for part in args.output.resolve().parts):
        parser.error("output inside the runtime is forbidden")
    with args.input.open(encoding="utf-8-sig", newline="") as handle:
        patched = transform(handle.read(), revert=args.revert)
    with args.output.open("x", encoding="utf-8", newline="") as handle:
        handle.write(patched)
    print("Offline C# source emitted; no running client binaries were changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
