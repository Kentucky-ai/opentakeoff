# Ported from Kentucky AI research opentakeoff/bakeoff/pdfops.py @ e019c60 (Apache-2.0, (c) Kentucky AI). Provenance: untagged.
"""pdfminer's interpreter loop, each operator's method found once (#368).

PDFPageInterpreter.execute runs a content stream's operators one by one, and
for each it spells its method's name afresh ("do_" and the operator with three
replaces), asks whether the interpreter has it, gets it and counts its
operands: on 080_CA's sheet 1, 2.3 million times. Once the content tokens are
read whole (pdftokens.py, #367), that loop is the largest single cost of the
table reader's read of the sheet.

install() gives the interpreter an execute that finds each operator's method
once per stream it runs and does the rest as pdfminer's does: the same streams
refused, the same methods called with the same operands in the same order, the
same operands left on the stack, and the same errors. Where anything could make
the two differ, pdfminer's own execute runs: pdfminer's STRICT mode, a debug
logger on the interpreter, an interpreter class with its own push, pop or
attribute lookup, or an interpreter holding a do_ attribute of its own. An
operator whose class attribute is not a plain function is run pdfminer's way.
And install() checks each pdfminer function this stands in for or leans on
against its source in pdfminer.six 20260107, the one it was compared on, and on
any other pdfminer leaves pdfminer's execute in place.
"""
from __future__ import annotations

import hashlib
import inspect
import logging
import types

from pdfminer import pdfinterp, psparser
from pdfminer.pdfinterp import PDFPageInterpreter
from pdfminer.psparser import PSKeyword

_execute = PDFPageInterpreter.execute
_push = PDFPageInterpreter.push
_pop = PDFPageInterpreter.pop
_UNSEEN = object()

# The pdfminer code this stands in for or leans on, by a fingerprint of its
# source in pdfminer.six 20260107 (the first 16 hex digits of its SHA-256).
_MIRRORS = {
    "PDFPageInterpreter.execute": "20909827cdb83ad1",
    "PDFPageInterpreter.push": "952ea757a3582f96",
    "PDFPageInterpreter.pop": "e410a84afb34869e",
    "psparser.keyword_name": "66adb540d2d88e06",
}


def _source(qualname: str):
    owner, name = qualname.split(".")
    target = PDFPageInterpreter.__dict__.get(name) if owner == "PDFPageInterpreter" else getattr(psparser, name, None)
    try:
        return inspect.getsource(target)
    except (OSError, TypeError):
        return None


def _same_pdfminer() -> bool:
    """Whether the pdfminer installed is the one this mirrors, function for
    function. A function whose source cannot be read counts as changed."""
    for qualname, fingerprint in _MIRRORS.items():
        source = _source(qualname)
        if source is None or hashlib.sha256(source.encode()).hexdigest()[:16] != fingerprint:
            return False
    return True


def _method(cls, keyword):
    """What pdfminer's loop finds for this operator on an instance of cls that
    holds no do_ attribute of its own: (function, operand count), (None, 0)
    where there is no such method, or None where the class's attribute is no
    plain function (pdfminer's own steps then run for it)."""
    name = psparser.keyword_name(keyword)
    method = "do_{}".format(name.replace("*", "_a").replace('"', "_w").replace("'", "_q"))
    for klass in cls.__mro__:
        if method in klass.__dict__:
            found = klass.__dict__[method]
            if type(found) is not types.FunctionType:
                return None
            return (found, found.__code__.co_argcount - 1)
    return (None, 0)


def _run_as_pdfminer(self, keyword) -> None:
    """One operator, pdfminer's loop's steps (STRICT and debug are off here)."""
    name = psparser.keyword_name(keyword)
    method = "do_{}".format(name.replace("*", "_a").replace('"', "_w").replace("'", "_q"))
    if hasattr(self, method):
        func = getattr(self, method)
        nargs = func.__code__.co_argcount - 1
        if nargs:
            args = self.pop(nargs)
            if len(args) == nargs:
                func(*args)
        else:
            func()


def execute(self, streams) -> None:
    """PDFPageInterpreter.execute, each operator's method found once per call."""
    cls = type(self)
    if (pdfinterp.settings.STRICT or pdfinterp.log.isEnabledFor(logging.DEBUG)
            or cls.push is not _push or cls.pop is not _pop
            or cls.__getattribute__ is not object.__getattribute__ or hasattr(cls, "__getattr__")
            or any(name.startswith("do_") for name in self.__dict__)):
        return _execute(self, streams)
    # The streams to run, refused and tracked as pdfminer's execute does.
    valid_streams = []
    self.stream_ids.clear()
    for obj in streams:
        stream = pdfinterp.stream_value(obj)
        if stream.objid is None:
            pdfinterp.log.warning("Execute called on non-indirect object (inline image?) %r", stream)
            continue
        if stream.objid in self.parent_stream_ids:
            pdfinterp.log.warning("Refusing to execute circular reference to content stream %d", stream.objid)
        else:
            valid_streams.append(stream)
            self.stream_ids.add(stream.objid)
    try:
        parser = pdfinterp.PDFContentParser(valid_streams)
    except pdfinterp.PSEOF:
        return
    nextobject = parser.nextobject
    eof = pdfinterp.PSEOF
    methods = {}
    while True:
        try:
            obj = nextobject()[1]
        except eof:
            break
        if isinstance(obj, PSKeyword):
            found = methods.get(obj, _UNSEEN)
            if found is _UNSEEN:
                found = methods[obj] = _method(cls, obj)
            if found is None:
                _run_as_pdfminer(self, obj)
                continue
            func, nargs = found
            if func is None:
                continue
            if nargs:
                stack = self.argstack
                args = stack[-nargs:]
                self.argstack = stack[:-nargs]
                if len(args) == nargs:
                    func(self, *args)
            else:
                func(self)
        else:
            self.argstack.append(obj)


def install() -> bool:
    """Run content streams this way in this process, over the pdfminer this
    mirrors only."""
    if PDFPageInterpreter.__dict__.get("execute") is execute:
        return True
    if not _same_pdfminer():
        return False
    PDFPageInterpreter.execute = execute
    return True
