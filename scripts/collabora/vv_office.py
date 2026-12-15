"""Voice editing inside the editor: run(request) is called by the page (postMessage CallPythonScript) and runs a list
of catalogue actions on the open document. Only the fixed catalogue in vv_common.SCHEMA can run: no code, no UNO names,
no paths come in from outside. All changes of one request are one undo step. Installed by install_collabora.sh."""
import json

import vv_common as c


def _module(doc):
    if doc.supportsService("com.sun.star.text.TextDocument"):
        import vv_writer as m
        return "writer", m
    if doc.supportsService("com.sun.star.sheet.SpreadsheetDocument"):
        import vv_calc as m
        return "calc", m
    if doc.supportsService("com.sun.star.presentation.PresentationDocument"):
        import vv_impress as m
        return "impress", m
    raise c.ActionError("unsupported")


def _history(um, op, count):
    """One step = one undo entry. Nothing to undo at all = "empty"; fewer steps than asked is fine."""
    done = 0
    for _ in range(count):
        if not (um.isUndoPossible() if op == "undo" else um.isRedoPossible()):
            break
        um.undo() if op == "undo" else um.redo()
        done += 1
    if not done:
        raise c.ActionError("empty")
    return {"value": str(done)}


def _run_all(doc, ctx, actions, results):
    app, mod = _module(doc)
    actions = [c.check(a, app) for a in actions]         # everything is checked before anything runs
    if any(a["op"] not in c.READ_ONLY for a in actions):     # undo and redo too: undo in an open cell edit ends the session
        getattr(mod, "prepare", lambda *_: None)(doc, ctx)   # finishes typing that is still open (Calc cell, Impress box)
    um, in_ctx = doc.getUndoManager(), False
    try:
        for a in actions:
            op = a["op"]
            if op in ("undo", "redo"):
                if in_ctx:                               # not allowed while a context is open
                    um.leaveUndoContext()
                    in_ctx = False
                r = _history(um, op, a["count"])
                getattr(mod, "reset", lambda d: None)(doc)
            else:
                if not in_ctx and op not in c.READ_ONLY:
                    um.enterUndoContext("Voice edit")
                    in_ctx = True
                r = mod.run(doc, ctx, a)
            results.append({"op": op, "ok": True, **(r or {})})
    finally:
        if in_ctx:
            um.leaveUndoContext()


def run(request="", *_):
    out, results = {"v": 1, "id": "", "ok": False, "error": None, "results": []}, []
    actions = []
    try:
        req = json.loads(request)
        out["id"] = str(req.get("id", ""))[:32]
        actions = req.get("actions")
        if req.get("v") != 1 or not isinstance(actions, list) or not 1 <= len(actions) <= c.MAX_ACTIONS:
            raise c.ActionError("bad_action")
        _run_all(XSCRIPTCONTEXT.getDocument(), XSCRIPTCONTEXT.getComponentContext(), actions, results)  # noqa: F821
        out["ok"] = True
    except c.ActionError as e:
        out["error"] = e.code
    except (ValueError, TypeError, AttributeError) as e:
        out["error"] = "bad_action" if not actions else "failed"
        out["why"] = type(e).__name__                    # the type only, never text
    except Exception as e:                               # UNO exceptions are plain Exceptions
        out["error"], out["why"] = "failed", type(e).__name__
    if not out["ok"] and isinstance(actions, list) and len(results) < len(actions) and isinstance(actions[len(results)], dict):
        results.append({"op": str(actions[len(results)].get("op", ""))[:20], "ok": False})
    out["results"] = results
    return json.dumps(out, ensure_ascii=False)


g_exportedScripts = (run,)
