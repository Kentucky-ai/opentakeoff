"""The Library's AI assembly help, on Kentucky AI models through the sign-in (no keys in the app).

Two jobs, both checked before anything is used:

- ``pick_parts``: for one assembly the company prices, which of the company's OWN items fills each part (and what else a
  crew would buy for it). The model only points at items by their number on the company's list; an index that is not
  on the list is dropped. Prices always come from the list. Quantities come from the recipe's rules and the company's
  defaults; a quantity the model gives is used only where no rule can convert the item's unit, and is marked a draft.
- ``sort_trades``: the trade of the lines the rules leave weak or tied, among the company's trades (kept for a
  company that asks for it; free sorting runs on the computer, library_sort and the company's own trades).

Free to every Kentucky AI account (owner 2026-12-10: no card, no AI switched on): the calls go to the platform's free
Library setup route, which picks and pays for the model, like the free price-list reader. Signed out, the call raises
``kentucky_ai.PaidFeatureLocked`` (signed_in False) and the person is asked to sign in, nothing else. Plain importing
never calls a model.

The model is the company's Kentucky AI model for this work (OTP_LIBRARY_AI_MODEL overrides; measured 2026-12-10 on 92
fictional companies: a GLM-5.x class model built 93 % of hand-built assemblies from the company's own list, against 64 %
for the rules alone; see docs/library-import/testing.md).
"""
from __future__ import annotations

import json
import os
import re

FEATURE = 'library_setup'                       # a free service (kentucky_ai.FREE_SERVICES)
PATH = '/app/library/complete/'
LOG_KIND = 'library_assembly'
PREFERRED = ('glm-5-4', 'glm-5', 'glm', 'deepseek')   # GLM-5.4 first (owner 2026-12-10), then the families measured best
MAX_ITEMS = 400                                  # list items sent for one assembly (the most likely ones first)


def model() -> str:
    """The model for Library assembly work: OTP_LIBRARY_AI_MODEL, else the company's best measured family on its Kentucky
    AI models, else the app's default extraction model."""
    if os.getenv('OTP_LIBRARY_AI_MODEL'):
        return os.environ['OTP_LIBRARY_AI_MODEL']
    try:
        import llm
        ids = sorted(llm._kentucky_models())
        for family in PREFERRED:
            hit = next((i for i in ids if family in i.lower() and 'reason' not in i.lower()), '')
            if hit:
                return hit
    except Exception:   # noqa: BLE001 - no list of the company's models: the default
        pass
    return ''


def complete(system: str, user: str, *, max_tokens: int = 3000) -> str:
    """One completion on the platform's free Library setup route (POST {platform}/api/ka/app/library/complete/: body
    {system, messages, max_tokens, kind, model}; answers the chat-completions shape, or 429 when the company's free daily
    allowance is used up). The platform chooses and pays for the model; ``model`` is only the app's preference (the
    families measured best for this job). Signed out: kentucky_ai.PaidFeatureLocked (signed_in False)."""
    import kentucky_ai
    body = {'system': system, 'messages': [{'role': 'user', 'content': user}], 'max_tokens': max_tokens,
            'kind': LOG_KIND, 'model': model() or 'glm-5', 'thinking': False}
    r = kentucky_ai.call(FEATURE, 'POST', PATH, json_body=body, gate=False, timeout=180, passthrough=(400, 404, 413, 422, 429))
    if r.status_code != 200:
        why = ''
        try:
            j = r.json() or {}
            why = str((j.get('error') or {}).get('message') or j.get('detail') or '')[:300]
        except (ValueError, AttributeError, TypeError):
            pass
        raise kentucky_ai.PaidServiceError(why or ("Today's free setup help is used up; it resets tomorrow." if r.status_code == 429
                                                   else f"Kentucky AI's setup help answered {r.status_code}"))
    j = r.json() or {}
    if isinstance(j.get('text'), str):
        return j['text']
    try:
        msg = j['choices'][0]['message']['content']
    except (KeyError, IndexError, TypeError):
        return ''.join(b.get('text', '') for b in j.get('content') or [] if isinstance(b, dict) and b.get('type') == 'text')
    return msg if isinstance(msg, str) else ''.join(b.get('text', '') for b in msg or [] if isinstance(b, dict))


# tests and the benchmark script put their own answerer here (a recorded answer, or another endpoint)
COMPLETE = complete


def _json(text: str) -> dict:
    m = re.search(r'\{.*\}', text or '', re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _number(value):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


# ── which of the company's items fills each part ──────────────────────────────────────────────────────────────────
PICK_SYSTEM = ("You are a senior US construction estimator. You build an assembly from a company's OWN price list. "
               "Point at items only by their number on the list; never invent an item. Say how much ONE unit of the "
               "assembly takes of each item in plain terms, waste included: pieces, LF, SF, gallons, pounds, CY, board "
               "feet, tons, days/weeks/months. Never in packages (not boxes, rolls, pails, C or M): the app converts. "
               "Answer with JSON only.")
OF = ('each', 'LF', 'SF', 'gal', 'lb', 'CY', 'BF', 'ton', 'day', 'week', 'month', 'LS')


def pick_prompt(name: str, measure: str, parts: list[dict], items: list[dict], notes: str = '', locked: list[str] = ()) -> str:
    lst = '\n'.join(f"{i}. {it.get('name')} | unit: {it.get('unit') or 'ea'} | ${it.get('unit_cost')}" for i, it in enumerate(items))
    per = {'area': 'SF', 'linear': 'LF', 'count': 'EA', 'volume': 'CY'}.get(measure, measure)
    want = []
    for p in parts:
        line = f"- {p['key']}: {p['wants']}" + (f" ({p['rule']})" if p.get('rule') else '')
        if p.get('candidates'):
            line += f"; likely items: {', '.join(str(c) for c in p['candidates'])}"
        want.append(line)
    return (f"Company price list:\n{lst}\n\nBuild this assembly: \"{name}\", measured per 1 {per}.{(' ' + notes) if notes else ''}\n"
            + (f"Already decided (leave out): {'; '.join(locked)}\n" if locked else '')
            + (f"Parts to choose (use the part key; pick the item that fits best, or leave the part out when none fits):\n"
               + '\n'.join(want) + '\n\n' if want else '\n')
            + "Return {\"components\": [{\"index\": <list number>, \"part\": \"<part key or empty>\", \"amount\": <number>, "
              f"\"of\": \"<one of {'|'.join(OF)}>\", \"why\": \"<short rule, e.g. 16 in o.c. = 0.75 per LF + 15%>\"}}]}}. "
              f"amount is per 1 {per} of the assembly. Include every other material part a crew buys for this assembly from "
              "this list (part empty); leave out labor, equipment rentals and lump sums.")


def choose_qty(amount: float, of: str, item: dict, measure: str) -> tuple[float, str]:
    """The item's quantity from the model's amount: converted by code from the plain kind it named; but a model
    sometimes says packages anyway ("0.039 sheet" labelled SF): when only the figure as said fits the usual range for
    this kind of part, that one is used. ('ai_amount', or 'ai_draft' when nothing converts.)"""
    import library_checks as C
    import library_qty as Q
    q1 = Q.item_units(amount, of, item.get('unit'), item.get('name'))
    for other in item.get('aliases') or []:     # a pack size only another file's name for it gives ("... CTN 16")
        if q1:
            break
        q1 = Q.item_units(amount, of, item.get('unit'), other)
    exp = C.expected_range(item, measure)
    banded = bool(exp and exp.get('min') is not None)
    fits = lambda q: bool(q and banded and exp['min'] <= q <= exp['max'])
    if q1 and (fits(q1) or not banded):
        return q1, 'ai_amount'
    if fits(amount):
        return amount, 'ai_amount'                     # it said the item's own unit after all
    for kind in ('ea', 'lf', 'sf', 'gal', 'lb', 'cy'):  # the kind it meant, when its word was wrong or missing
        q = Q.item_units(amount, kind, item.get('unit'), item.get('name'))
        if fits(q):
            return q, 'ai_amount'
    if q1:
        return q1, 'ai_amount'
    return amount, 'ai_draft'


def pick_parts(name: str, measure: str, parts: list[dict], items: list[dict], notes: str = '', locked: list[str] = ()) -> dict:
    """{'parts': {key: {'item', 'qty', 'qty_source', 'amount', 'of', 'why'}}, 'extra': [same]}; items only from `items`
    (an index off the list is dropped). The plain amount is turned into the item's unit by code (library_qty); when it
    cannot be, the amount stays as a draft to check."""
    import library_qty as Q
    data = _json(COMPLETE(PICK_SYSTEM, pick_prompt(name, measure, parts, items, notes, locked)))
    keys = {p['key'] for p in parts}
    out = {'parts': {}, 'extra': []}
    used = set()
    rows = data.get('components')
    if not isinstance(rows, list):          # an older answer shape: {"parts": {...}, "extra": [...]}
        rows = [dict(v, part=k) for k, v in (data.get('parts') or {}).items() if isinstance(v, dict)] + list(data.get('extra') or [])
    for c in rows:
        if not isinstance(c, dict):
            continue
        try:
            i = int(c.get('index'))
        except (TypeError, ValueError):
            continue
        if not 0 <= i < len(items) or items[i].get('id') in used:
            continue
        item = items[i]
        used.add(item.get('id'))
        amount, of = _number(c.get('amount')), str(c.get('of') or '')
        qty, src = None, 'ai_draft'
        if amount:
            qty, src = choose_qty(amount, of, item, measure)
        elif _number(c.get('qty_per_unit')):
            qty = _number(c.get('qty_per_unit'))
        pick = {'item': item, 'qty': qty, 'qty_source': src, 'amount': amount, 'of': of, 'why': str(c.get('why') or '')[:160]}
        part = str(c.get('part') or '')
        if part in keys and part not in out['parts']:
            out['parts'][part] = pick
        else:
            out['extra'].append(pick)
    return out


# ── the second look: what is missing, what does not belong ────────────────────────────────────────────────────
REVIEW_SYSTEM = ("You are a senior US construction estimator checking a colleague's assembly against the company's own price "
                 "list. Add only material parts a crew really buys for this assembly that are missing; remove only parts "
                 "that do not belong (another trade's work, a duplicate, the wrong size or type for this assembly). When it "
                 "is right, change nothing. Answer with JSON only.")


def review_parts(name: str, measure: str, built: list[dict], items: list[dict]) -> dict:
    """{'add': [pick, ...], 'remove': {item id: why}} from a second call that sees the built assembly and the list."""
    import library_qty as Q
    per = {'area': 'SF', 'linear': 'LF', 'count': 'EA', 'volume': 'CY'}.get(measure, measure)
    lst = '\n'.join(f"{i}. {it.get('name')} | unit: {it.get('unit') or 'ea'} | ${it.get('unit_cost')}" for i, it in enumerate(items))
    has = '\n'.join(f"- {c.get('item')} ({c.get('qty_per')} {c.get('unit')} per {per})" for c in built)
    prompt = (f"Company price list:\n{lst}\n\nAssembly: \"{name}\", per 1 {per}. Parts so far:\n{has}\n\n"
              "Return {\"add\": [{\"index\": <list number>, \"amount\": <number per 1 " + per + ">, \"of\": \"<each|LF|SF|gal|lb|CY|BF|ton>\", "
              "\"why\": \"<short>\"}], \"remove\": [{\"item\": \"<exact part name from Parts so far>\", \"why\": \"<short>\"}]}.")
    data = _json(COMPLETE(REVIEW_SYSTEM, prompt))
    out = {'add': [], 'remove': {}}
    have = {c.get('item_id') for c in built}
    for c in data.get('add') or []:
        if not isinstance(c, dict):
            continue
        try:
            i = int(c.get('index'))
        except (TypeError, ValueError):
            continue
        if not 0 <= i < len(items) or items[i]['id'] in have:
            continue
        item = items[i]
        have.add(item['id'])
        amount, of = _number(c.get('amount')), str(c.get('of') or '')
        qty, src = choose_qty(amount, of, item, measure) if amount else (None, 'ai_draft')
        out['add'].append({'item': item, 'qty': qty, 'qty_source': src, 'amount': amount,
                           'of': of, 'why': str(c.get('why') or '')[:160]})
    names = {str(c.get('item') or '').strip().lower(): c.get('item_id') for c in built}
    for c in data.get('remove') or []:
        if isinstance(c, dict) and str(c.get('item') or '').strip().lower() in names:
            out['remove'][names[str(c['item']).strip().lower()]] = str(c.get('why') or '')[:160]
    return out


# ── finishing an assembly by chat ─────────────────────────────────────────────────────────────────────────────────
CHAT_SYSTEM = ("You help a construction estimator finish one assembly from their company's OWN price list. They tell you how "
               "they build it; you turn that into edits. Point at items only by their number on the list and at the "
               "assembly's parts only by their part number; never invent an item. Amounts are per ONE unit of the "
               "assembly's measure in plain terms (pieces, LF, SF, gal, lb, CY, BF, ton, day, week, month), never packages, "
               "except when the estimator says how many are in one package (16 tiles in a carton): then give the amount in "
               "that package, with the package as its unit. "
               "When something is unclear or not on their list, ask one short question instead of guessing. "
               "Answer with JSON only.")


def chat_edits(name: str, measure: str, parts: list[dict], items: list[dict], message: str, history: list[dict]) -> dict:
    """{'reply': str, 'changes': [{'action': 'set'|'add'|'remove'|'swap'|'keep', 'part': n, 'item': item, 'qty', 'qty_source',
    'why'}]}: the person's words turned into edits on the assembly; items only from `items`, parts only from `parts`."""
    per = {'area': 'SF', 'linear': 'LF', 'count': 'EA', 'volume': 'CY'}.get(measure, measure)
    lst = '\n'.join(f"{i}. {it.get('name')} | unit: {it.get('unit') or 'ea'} | ${it.get('unit_cost')}" for i, it in enumerate(items))
    has = '\n'.join(f"P{n}. {c.get('item')} | {c.get('qty_per')} {c.get('unit')} per {per}"
                    + (' (estimate, not confirmed)' if not c.get('included') else '') for n, c in enumerate(parts))
    past = '\n'.join(f"{h.get('role', 'user')}: {str(h.get('content') or '')[:400]}" for h in (history or [])[-6:])
    prompt = (f"Company price list:\n{lst}\n\nAssembly: \"{name}\", per 1 {per}. Parts now:\n{has or '(none yet)'}\n\n"
              + (f"Conversation so far:\n{past}\n\n" if past else '')
              + f"Estimator: {message}\n\n"
              "Return {\"reply\": \"<one or two plain sentences: what you changed, or your question>\", \"changes\": ["
              "{\"action\": \"set\", \"part\": <P number>, \"amount\": <number>, \"of\": \"<each|LF|SF|gal|lb|CY|BF|ton|day|week|month|the item's package>\"}, "
              "{\"action\": \"add\", \"index\": <list number>, \"amount\": <number>, \"of\": \"...\"}, "
              "{\"action\": \"remove\", \"part\": <P number>}, {\"action\": \"keep\", \"part\": <P number>}, "
              "{\"action\": \"swap\", \"part\": <P number>, \"index\": <list number>}]}. "
              f"amount is per 1 {per} of the assembly, waste included.")
    data = _json(COMPLETE(CHAT_SYSTEM, prompt, max_tokens=2000))
    out = {'reply': str(data.get('reply') or '')[:600], 'changes': []}
    for c in data.get('changes') or []:
        if not isinstance(c, dict):
            continue
        act = str(c.get('action') or '').lower()
        try:
            part = int(str(c.get('part')).lstrip('Pp')) if c.get('part') is not None else None
        except (TypeError, ValueError):
            part = None
        try:
            idx = int(c.get('index')) if c.get('index') is not None else None
        except (TypeError, ValueError):
            idx = None
        if part is not None and not 0 <= part < len(parts):
            continue                                     # a part that is not in the assembly: dropped
        if idx is not None and not 0 <= idx < len(items):
            continue                                     # an item that is not on the list: dropped
        item = items[idx] if idx is not None else (parts[part] if part is not None else None)
        qty, src = None, None
        amount = _number(c.get('amount'))
        if amount and item is not None:
            target = items[idx] if idx is not None else {'name': parts[part].get('item'), 'unit': parts[part].get('unit')}
            qty, src = choose_qty(amount, str(c.get('of') or ''), target, measure)
            pack = str(target.get('unit') or '').strip().lower().rstrip('.')
            if src == 'ai_draft' and pack and str(c.get('of') or '').strip().lower().rstrip('s.') == pack.rstrip('s'):
                qty, src = amount, 'ai_amount'           # in the item's own package, from the size the estimator gave
        if act == 'set' and part is not None and qty:
            out['changes'].append({'action': 'set', 'part': part, 'qty': qty, 'qty_source': src})
        elif act == 'add' and idx is not None and qty:
            out['changes'].append({'action': 'add', 'item': items[idx], 'qty': qty, 'qty_source': src})
        elif act == 'remove' and part is not None:
            out['changes'].append({'action': 'remove', 'part': part})
        elif act == 'keep' and part is not None:
            out['changes'].append({'action': 'keep', 'part': part})
        elif act == 'swap' and part is not None and idx is not None:
            out['changes'].append({'action': 'swap', 'part': part, 'item': items[idx]})
    return out


# ── trades of the lines the rules leave open ──────────────────────────────────────────────────────────────────────
def sort_trades(names: list[str], choices: list[str], company: list[str]) -> list[str]:
    """One trade per name (from `choices`, '' when the model gives none of them)."""
    if not names:
        return []
    lst = '\n'.join(f'{i}. {n}' for i, n in enumerate(names))
    hint = (f"\nThis company works in: {', '.join(company)}. Choose among them unless an item plainly belongs elsewhere."
            if company else '')
    raw = COMPLETE("You sort a construction company's price list lines into trades. Answer with JSON only.",
                   f"Trades: {', '.join(choices)}.{hint}\n\nLines:\n{lst}\n\n"
                   "Answer {\"trades\": [\"<trade of line 0>\", \"<trade of line 1>\", ...]} in the same order.",
                   max_tokens=min(6000, 40 * len(names) + 200))
    got = _json(raw).get('trades') or []
    allowed = set(choices)
    return [(str(got[i]).strip().lower() if i < len(got) and str(got[i]).strip().lower() in allowed else '') for i in range(len(names))]
