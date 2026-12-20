"""The deterministic front of every chat turn (2026-10-27, Track A): classify the request, answer what the project record
holds in code, and hand the model only what code cannot finish, with the answer already in hand.

classify(message)  every request → one class:
    lookup   mark / code ("what is CPT-2", "light fixture type C", "the LVT product"), room(s) ("finishes in the
             second-floor break room", "offices A104-A107", "the restrooms"), door(s) ("door A217", "doors 101-105"),
             schedule ("how many doors are on the door schedule", "list the light fixture types", "what's on panel B",
             "what hardware sets"), count on the plans ("count the plumbing fixtures in the restrooms", "how many C3 in
             the classrooms"), sheet ("which sheet shows the RCP", "list the electrical sheets"), spec (Track C's
             spec_facts), project facts (code, occupancy, loads, scope, areas, issue status: Track B's project_facts),
             status ("what's left")
    action   takeoff / measure / place / draw / trace / propose (an explicit verb, or "take off"), price / estimate,
             RFI / decision, edit (change, delete, accept, export)
    other    anything else: the model answers as before
  A write (a takeoff, a pencil proposal) starts ONLY on an explicit action verb (``write`` True): "how many doors" reads the
  door schedule, "count the fixtures on P202A" reads the canvas counts, and the reply offers the takeoff as one click.

intent(message)    the record op for a lookup ({"op", "arg"[, "args"]}), else None
answer(...)        the composite (project_record/answers.py), with the record's open conflicts, near keys and coverage
render(op, res)    the reply in code for a complete answer (status ok / not_taken_off / not_in_record)
handoff_note(...)  for a partial answer: the classifier's intent, the composite JSON and the one bounded read of the pages
                   the record names, as the server record the model reads first (and the same results seeded in the turn's
                   guard, so asking again returns them, never a rerun)
"""
from __future__ import annotations

import json
import logging
import re

log = logging.getLogger("spline")

# ── the classifier ──────────────────────────────────────────────────────────────────────────────────────────────────

_PREFIX = re.compile(r"^\s*(?:ok(?:ay)?|great|thanks|thank you|now|so|then|and|also|next|alright|hey|hi|go ahead and|"
                     r"please|pls|kindly|can you|could you|would you|will you|can we|could we|let'?s|let us|i need you to|"
                     r"i want you to|i'?d like you to|we need to|i need to)\b[\s,:]*", re.I)
_TAKE = r"take\s*-?\s*offs?|takeoffs?"
# an explicit request to do work on the canvas: the verb leads the sentence ("take off the floors", "run the electrical",
# "measure the walls", "please draw the base") or "take off" as a verb anywhere ("can we get a takeoff of the doors")
_WRITE_LEAD = re.compile(r"^(?:" + _TAKE + r"|measure|re-?measure|quantify|place|draw|trace|outline|propose|detect|digitize|"
                         r"redo|re-?run|rerun|run|start|continue|derive|auto-?count|mark\s+up|"
                         r"(?:do|finish|complete)\s+(?:the|a|an|this|that|these|those|it|all|every|each|my|our|rest|up|off)\b)\b",
                         re.I)
_WRITE_ANY = re.compile(r"\b(?:take\s*-?\s*off|takeoff)\s+(?:the|all|every|each|this|these|those|my|our|of|for|on|"
                        r"\w+\s+(?:on|for|in|from))\b|\b(?:do|run|start|redo|rerun|finish|complete)\s+(?:the|a|an|my|our|this)?\s*"
                        r"(?:[\w/-]+\s+){0,3}(?:" + _TAKE + r"|procedure|count)\b|\b(?:place|draw|trace|propose)\s+(?:the|a|an|all|"
                        r"every|pencil|markers?|shapes?|lines?)\b|\b(?:measure|derive)\s+(?:the|all|every|each|this|these)\b", re.I)
_PRICE = re.compile(r"\$|\b(?:price[sd]?|pricing|estimate|estimating|labor\s+rates?|unit\s+costs?|costs?|markup|margin|"
                    r"bid\s+(?:total|price)|per\s+(?:sf|sy|lf|ea|square|linear))\b", re.I)
# an RFI / decision is an action only when asked for ("draft an RFI", "raise a decision"); "what RFIs are on this set" is a
# question about the documents
_RFI = re.compile(r"^(?:draft|write|raise|create|open|send|prepare|log|file|submit|start|make|issue|ask)\b.{0,60}?"
                  r"\b(?:rfis?|request\s+for\s+information|decisions?|question\s+to\s+the\s+(?:architect|engineer|owner))\b", re.I)
_EDIT = re.compile(r"^(?:change|edit|delete|remove|set|accept|reject|rename|move|merge|split|export|email|send|correct|fix|"
                   r"update|assign|apply|undo|clear|hide|save|upload|create|make|add|put|copy|duplicate|calibrate|"
                   r"approve|withdraw|replace|swap|switch|use)\b", re.I)
_QUESTION = re.compile(r"^(?:what|what's|whats|which|who|where|when|why|is|are|does|do|did|has|have|can|could|should|how|"
                       r"tell|show|list|give|describe|look\s*up|lookup|find|explain|summari[sz]e|confirm|check)\b|\?\s*$", re.I)

STATUS = re.compile(r"^\s*(?:what(?:'s| is)\s+(?:left|remaining|still open|outstanding)(?:\s+to do)?|"
                    r"what do (?:we|i) still need(?:\s+to do)?|(?:project|bid) status|where (?:are|do) we stand|status(?: check)?|"
                    r"are we ready to bid|(?:what's|what is) the (?:bid )?readiness|bid readiness)\s*\??\s*$", re.I)
SPEC = re.compile(r"\bspec(?:ification)?s?\b|\bsection\s+\d{2}\s?\d{2}(?:\s?\d{2})?\b|\bproject\s+manual\b|"
                  r"\bdivision\s+\d{1,2}\b|\bbasis\s+of\s+design\b|\bsubmittals?\b|\bwarrant(?:y|ies)\b|\bspecified\b", re.I)
# project facts (Track B's project_facts topics); the key is the topic the composite takes
FACT_TOPICS = (
    ("issue", re.compile(r"\breleased?\s+for\s+construction|\bnot\s+for\s+construction|\bfor\s+construction\b|\bissue[ds]?\b|"
                         r"\bissue\s+status\b|\brevis(?:ed|ions?)\b|\bpermit\s+set\b|\bbid\s+set\b|\baddend(?:um|a)\b|"
                         r"\bstamp(?:ed|s)?\b|\bwhat\s+set\b|\bcurrent\s+set\b|\brfis?\b", re.I)),
    # facts the record holds whole (elevations and datums, referenced documents, assembly materials, criteria and code
    # tables, fire protection criteria): routed to project_facts before any room, schedule, spec or item-type reading
    ("elevation", re.compile(r"\b(?:finish(?:ed)?\s+floor|floor|slab|footing|steel|parapet|bearing|roof|level|datum|"
                             r"benchmark|ffe|f\.f\.|spot|grade)\s+elevations?\b|\belevations?\s+(?:of|at|for)\s+(?:the\s+)?"
                             r"(?:finish|floor|slab|top|level|roof|footing|steel|parapet|lab|bench|first|second|ground|main)|"
                             r"\btop\s+of\s+(?:the\s+)?(?:slab|steel|footing|parapet|wall|deck|joist|beam|concrete|masonry|"
                             r"roof|framing|bearing)\b|\bt\.\s?o\.\s?\w+|\bbench\s?marks?\b|\bdatums?\b|\bffe\b|"
                             r"\b(?:level|floor)\s+(?:elevation|height)s?\b|\bhow\s+high\s+is\s+(?:the\s+)?\w*\s*(?:level|floor|mezzanine)\b|"
                             r"\b(?:lab|mezzanine|upper|lower)\s+level\b.*\b(?:above|below|relative|height|elevation)\b", re.I)),
    ("references", re.compile(r"\bgeo-?tech\w*\s+(?:report|engineer|firm|consultant|investigation)|\bsoils?\s+(?:report|engineer|"
                              r"investigation)\b|\bsurvey(?:or|ed)?\b|\btesting\s+(?:agency|lab\w*)|\bspecial\s+inspect\w*|"
                              r"\bwho\s+(?:prepared|did|wrote|performed)\s+the\s+(?:survey|report|geotech\w*|soils)|"
                              r"\breferenced\s+(?:documents?|reports?)\b|\b(?:hazmat|hazardous\s+materials?|environmental|civil|"
                              r"structural|mechanical|electrical|plumbing|landscape|geotechnical|testing)\s+consultants?\b|"
                              r"\bproject\s+team\b|\bdesign\s+team\b", re.I)),
    ("general_info", re.compile(r"\bchild[- ]occupied\b|\bhazmat\b|\bhazardous\s+materials?\b|\basbestos\b|\blead[- ]based\b|"
                                r"\bnotifications?\b|\bgeneral\s+information\b|\bproject\s+description\b|"
                                r"\bfacility\s+(?:classification|type)\b|\bclassified\s+as\b|\bspec(?:ification)?s?\s+divisions?\b", re.I)),
    ("foundation", re.compile(r"\bfrost\s+(?:depth|line)\b|\bsubgrade\s+(?:modulus|reaction)\b|\bmodulus\s+of\s+subgrade\b|"
                              r"\bbearing\s+(?:increase|pressure|capacity)\b|\bshort[- ]term\s+(?:increase|bearing)\b|"
                              r"\b(?:passive|active|lateral\s+earth)\s+pressure\b|\b(?:geotechnical|foundation)\s+design\b|"
                              r"\bslab[- ]on[- ]grade\s+live\s+load\b|\bslab\s+live\s+load\b|\bcoefficient\s+of\s+friction\b", re.I)),
    # wood / light-gauge framing printed in the structural general notes: rafters and joists by size and spacing, studs,
    # subfloor and sheathing with their nailing (the facts composite's framing / sheathing topics)
    ("framing", re.compile(r"\bsub-?floor(?:ing)?\b|\brafters?\b|\b(?:stud|joist|rafter|truss)\s+(?:size|spacing|gauge|gage)s?\b|"
                           r"\b(?:nailing|nail\s+(?:pattern|spacing|schedule)|fasten(?:ing|er)\s+schedule)\b|"
                           r"\b(?:roof|floor|wall)\s+sheathing\b|\bsheathing\s+(?:thickness|nailing|type)\b|\bframing\b|"
                           r"\b(?:ceiling|floor)\s+joists?\b|\bstuds?\s+(?:at|@)\b|\bo\.?c\.?\s+spacing\b", re.I)),
    ("assembly", re.compile(r"\bsheathing\b|\broof\s+deck(?:ing)?\b|\b(?:metal|steel)\s+deck(?:ing)?\b|\bvapou?r\s+(?:retarder|barrier)s?\b|"
                            r"\bslab\s+(?:thickness|reinforc\w*|on\s+grade|mesh)\b|\bthick(?:ness)?\s+(?:of\s+)?(?:the\s+)?slab\b|"
                            r"\bstuds?\s+(?:gauge|gage|size)\b|\bgauge\s+(?:of\s+)?(?:the\s+)?(?:metal\s+|steel\s+)?studs?\b|"
                            r"\binsulation\b(?!\s+(?:contractor|subcontractor))", re.I)),
    ("criteria", re.compile(r"\bconcrete\s+cover\b|\bclear\s+cover\b|\bcover\s+(?:over|for|to|on)\s+(?:the\s+)?(?:rebar|reinforc\w*|bars?)|"
                            r"\bcode\s+(?:analysis|summary|table|review)\b|\ballowable\s+(?:building\s+)?(?:height|area|stories|number)|"
                            r"\bactual\s+(?:building\s+)?(?:height|area|stories)\b|\bcast\s+against\s+earth\b", re.I)),
    ("sprinkler", re.compile(r"\bfire\s+(?:protection|suppression|sprinkler)\s+(?:design|criteria|data|system|density|"
                             r"hazard|requirements)|\bsprinkler\s+(?:design\s+)?criteria\b|\bflow\s+test\b|\bwater\s+supply\s+"
                             r"(?:data|test|information)|\bduration\s+of\s+supply\b|\bhazard\s+classification\b", re.I)),
    ("occupancy", re.compile(r"\boccupan(?:cy|t|ts|t\s+load)\b|\buse\s+group\b|\bclassif(?:ied|ication)\b|\begress\b|"
                             r"\blife\s+safety\b", re.I)),
    ("construction_type", re.compile(r"\bconstruction\s+type\b|\btype\s+of\s+construction\b|\bfire\s+(?:resistance|rating)\s+of\b", re.I)),
    ("loads", re.compile(r"\b(?:design|snow|wind|roof|floor|live|dead|seismic|lateral|ground\s+snow)\b[\w\s,/&-]{0,24}\bloads?\b|"
                         r"\bwind\s+speed\b|\bseismic\b|\bpsf\b|\b(?:wind|snow|rain|design|structural)\s+(?:design\s+)?(?:criteria|data|parameters)\b|\bframing\b|\bjoists?\b|\brafters?\b|\bstructural\s+(?:design|criteria)\b", re.I)),
    ("structural", re.compile(r"\bsoil\s+bearing|\bbearing\s+(?:pressure|capacity)|\bconcrete\s+strengths?|\bf'?c\b|\bpsi\b|"
                              r"\bsteel\s+grades?|\brebar\b|\breinforc\w+|\bslab(?:\s+on\s+grade)?\b|\bfoundations?\b|\bdeck(?:ing)?\b", re.I)),
    ("sprinkler", re.compile(r"\bsprinklered\b|\bdesign\s+density\b|\bsprinkler\s+(?:design|density|hazard|system)\b|"
                             r"\bhazard\s+(?:group|class)\b|\bhose\s+(?:stream|allowance)\b|\bgpm\b|\bfire\s+protection\s+system\b", re.I)),
    ("code", re.compile(r"\b(?:building|fire|energy|plumbing|mechanical|electrical|accessibility)\s+codes?\b|\bwhat\s+codes?\b|"
                        r"\bwhich\s+codes?\b|\bcodes?\s+govern|\bgoverning\s+codes?\b|\bibc\b|\bnfpa\b|\bnec\b|\bapplicable\s+codes?\b|"
                        r"\bcode\s+(?:analysis|summary|edition|year)\b", re.I)),
    ("area", re.compile(r"\bhow\s+big\b|\bbuilding\s+area\b|\bgross\s+(?:area|sf|square)\b|\b(?:size|area)\s+of\s+the\s+"
                        r"(?:renovation|project|building|work|addition)\b|\b(?:building\s+)?square\s+footage\b|"
                        r"\btotal\s+(?:building\s+)?(?:area|sf)\b|\barea\s+of\s+(?:alteration|work|renovation|remodel)\b|"
                        r"\b(?:work|alteration|renovation|scope)\s+areas?\b", re.I)),
    ("people", re.compile(r"\b(?:who\s+(?:is|are)|who's|name\s+of)\s+the\s+(?:architects?|engineers?|owners?|clients?|designers?|"
                          r"consultants?)\b|\b(?:architect|engineers?)\s+of\s+record\b|\bbid\s+(?:due|date|deadline)\b", re.I)),
    ("scope", re.compile(r"\bscope\s+of\s+(?:work|the\s+project)\b|\bwhat(?:'s| is)\s+(?:the\s+)?scope\b|\bnot\s+in\s+contract\b|"
                         r"\bby\s+others\b|\balternates?\b|\bin\s+(?:the\s+)?scope\b", re.I)),
    ("utilities", re.compile(r"\bexisting\s+service\b|\belectrical\s+service\b|\butility\b|\bservice\s+(?:size|entrance)\b", re.I)),
    ("roof", re.compile(r"\broof(?:ing)?\s+(?:slope|pitch|system|type|material|membrane|insulation|underlayment|assembly|covering|deck)\b|"
                        r"\b(?:slope|pitch|type)\s+of\s+(?:the\s+)?roof\b|\bwhat\s+(?:kind|type)\s+of\s+roof|\bstanding\s+seam\b|"
                        r"\btpo\b|\bepdm\b|\bshingles?\b|\bmodified\s+bitumen\b|\bwhat(?:'s| is)\s+the\s+roof(?:ing)?\b(?!\s+plan)", re.I)),
    ("identity", re.compile(r"\b(?:project|site|building|job)\s+(?:address|location|name|title)\b|\bwhat(?:'s| is)\s+the\s+address\b|"
                            r"\bwhere\s+is\s+(?:the|this)\s+(?:project|building|site)\b|\bwho\s+is\s+the\s+owner\b|\bowner(?:'s)?\s+name\b", re.I)),
    ("alternate", re.compile(r"\b(?:add|deduct|bid)\s+alternates?\b|\balternates?\s+(?:no\.?|#)?\s*\d|\bbase\s+bid\b|\bwhat\s+alternates\b", re.I)),
)
# what about a room: the first that matches; several finish words together ask for the finishes as a whole
_TOPIC_WORDS = (
    ("demolition", re.compile(r"\bdemo(?:lition|lish\w*)?\b|\bremov(?:e|ed|al|ing)\b|\bexisting\s+to\s+remain\b|\bsalvag", re.I)),
    ("scope", re.compile(r"\bscope\b|\bin\s+contract\b|\bn\.?i\.?c\.?\b|\bnot\s+part\s+of\b", re.I)),
    ("ceiling", re.compile(r"\bceilings?\b|\bclg\b|\bhow\s+(?:high|tall)\b|\bceiling\s+heights?\b|\bact\b|\brcp\b", re.I)),
    ("area", re.compile(r"\bareas?\b|\bsf\b|\bsq\.?\s*ft\b|\bsquare\s+f(?:ee|oo)t\w*\b|\bhow\s+big\b|\bsize\b", re.I)),
    ("base", re.compile(r"\bbase(?:board)?s?\b|\bcove\b", re.I)),
    ("wall", re.compile(r"\bwalls?\b|\bwainscot\w*|\bwall\s*cover\w*|\bfrp\b", re.I)),
    ("paint", re.compile(r"\bpaint(?:ed|s)?\b|\bcolou?rs?\b", re.I)),
    ("floor", re.compile(r"\bfloor(?:ing)?\s+(?:finish|tile|type|material)|\bflooring\b|\bcarpet\b|\blvt\b|\bvct\b|\bfloor\s+tile\b|"
                         r"\bwhat\s+floor\b|\bfloor\b(?!\s*plan)(?![\s-]*(?:one|two|three|\d))", re.I)),
    ("door", re.compile(r"\bdoors?\b", re.I)),
    ("finish", re.compile(r"\bfinish(?:es)?\b|\bmaterials?\b|\bwhat(?:'s| is)\s+in\b|\btile\b", re.I)),
)
_FINISH_TOPICS = {"base", "wall", "paint", "floor", "finish"}
_EARLY_FACTS = {"elevation", "references", "framing", "assembly", "criteria", "sprinkler", "general_info", "foundation"}


# schedule asks: a count of a scheduled thing, a list of types, what a schedule / panel says, the scheduled equipment
_SCHED_THING = (r"doors?|windows?|openings?|frames?|hardware\s+sets?|hw\s+sets?|hardware\s+groups?|"
                r"(?:light(?:ing)?\s+)?fixture\s+types?|(?:plumbing\s+)?fixture\s+types?|light(?:ing)?\s+fixture\s+types?|"
                r"luminaire\s+types?|types?|panels?|panelboards?|rtus?|units?|fans?|air\s+devices?|diffuser\s+types?|"
                r"rooms?\s+on\s+the\s+(?:finish\s+)?schedule|finish\s+codes?|finishes|fan\s+coils?|condensing\s+units?|"
                r"heat\s+pumps?|air\s+handl\w+|water\s+heaters?|exhaust\s+fans?")
# equipment and openings a schedule lists, named as a thing ("what are the exhaust fans", "is there a water heater")
_EQUIPMENT = re.compile(r"\b(?:exhaust\s+fans?|fans?|rtus?|rooftop\s+units?|air\s+handl\w+|ahus?|heat\s+pumps?|condensing\s+units?|"
                        r"fan\s+coils?|unit\s+heaters?|water\s+heaters?|ervs?|energy\s+recovery\s+\w+|split\s+systems?|"
                        r"overhead\s+doors?|coiling\s+doors?|hollow\s+metal\s+(?:doors?|frames?|panels?)|fire[\s-]+rated\s+doors?|"
                        r"roof\s+drains?|floor\s+drains?|water\s+closets?|lavator(?:y|ies)|urinals?|mop\s+sinks?|"
                        r"drinking\s+fountains?|toilet\s+accessor(?:y|ies)|column\s+types?|footings?|footing\s+sizes?|piers?|"
                        r"lintels?|panels?)\b", re.I)
SCHEDULE = re.compile(
    r"\b(?:on|in|from|per)\s+the\s+(?:[\w/&-]+\s+){0,3}schedules?\b|\bschedul(?:ed|es?)\b|\bwhat\s+does\s+the\s+[\w\s/-]{0,30}schedule\b|"
    r"\b(?:list|what\s+are|what's|whats|which\s+are|name)\s+(?:all\s+)?(?:of\s+)?the\s+(?:[\w/-]+\s+){0,3}(?:types|sets|marks)\b|"
    r"\bwhat\s+(?:[\w/-]+\s+){0,2}(?:types|hardware\s+sets)\b|\bhow\s+many\s+(?:[\w/-]+\s+){0,3}(?:types|kinds|hardware\s+sets)\b|"
    r"\b(?:what(?:'s|\s+is)\s+on|loads?\s+on|breakers?\s+(?:on|in)|circuits?\s+(?:on|in))\s+(?:the\s+)?(?:distribution\s+|branch\s+|"
    r"main\s+)?panel(?:board)?\s+[A-Z0-9][A-Z0-9().\-/]{0,10}|\bpanel(?:board)?\s+[A-Z0-9][A-Z0-9().\-/]{0,10}\s*\??\s*$|"
    r"\bconnected\s+load\b|\bwhich\s+(?:doors|windows|frames|openings)\b|\b(?:any|all)\s+(?:the\s+)?(?:doors|windows)\b|"
    r"\b(?:tables?|schedules?)\s+(?:are\s+|is\s+)?(?:printed\s+)?(?:on|in)\s+(?:sheet\s+)?[A-Z]{1,3}-?\d", re.I)
# a product or system named in words: "...panel system", "who makes ...", "manufacturer of ...", "what brand ..."
PRODUCT_ASK = re.compile(r"\b(?:who\s+(?:makes|manufactures|supplies)|manufacturer\s+(?:of|for)|what\s+(?:brand|make|product)|"
                         r"(?:brand|make|model)\s+(?:of|for)\b|or\s+(?:an?\s+)?(?:approved\s+)?equal)\b|"
                         r"\b(?!(?:fire\s+protection|sprinkler|electrical|plumbing|mechanical|hvac|building|alarm|the|a|an|"
                         r"what|which)\b)[a-z][\w-]{2,}\s+(?:[\w-]+\s+)?(?:panel\s+|wall\s+|roof(?:ing)?\s+|glazing\s+|"
                         r"daylighting\s+|cladding\s+|signage\s+|wayfinding\s+|railing\s+|partition\s+)?systems?\b", re.I)
_HOW_MANY = re.compile(r"\bhow\s+many\b|\bnumber\s+of\b|\bcount\s+of\b|\btotal\s+(?:number|count)\b", re.I)
# the keynotes (plural, or a keynote legend) a question asks for: with a view or level named, the keynotes drawn in it
_KEYNOTES_OF_VIEW = re.compile(r"\bkey\s*-?\s*notes\b|\bkey\s*-?\s*note\s+legend\b", re.I)
_SCHED_COUNT = re.compile(r"\bhow\s+many\s+(?:[\w-]+\s+){0,2}(?:" + _SCHED_THING + r")\b(?:\s+(?:are|is)\s+(?:there|scheduled|listed|in\s+the\s+set|"
                          r"on\s+the\s+(?:door|window|fixture|lighting|plumbing|hardware|finish)\s+\w+))?\s*\??", re.I)
_PLAN_PLACE = re.compile(r"\b(?:on|in)\s+(?:the|this|that|each|every)\s+(?:[\w/-]+\s+){0,3}(?:plans?|sheets?|drawings?|floors?|levels?|rooms?|"
                         r"offices?|restrooms?|classrooms?|labs?|corridors?|areas?|wings?)\b|\bon\s+[A-Z]{1,3}-?\d{2,4}[A-Z]?\b|"
                         r"\bin\s+(?:room|rm\.?)\s+\w+|\bin\s+the\s+[\w\s]{2,30}?\b(?:rooms?|offices?|restrooms?|classrooms?|labs?)\b|"
                         r"\bper\s+(?:room|floor|level|sheet)\b|\bthroughout\b|\bin\s+the\s+(?:lab|lobby|boardroom|corridor|hall)\b", re.I)
_COUNT_THINGS = re.compile(r"\b(?:fixtures?|devices?|receptacles?|outlets?|switch(?:es)?|lights?|luminaires?|diffusers?|grilles?|"
                           r"registers?|sprinkler\s+heads?|heads?|toilets?|water\s+closets?|urinals?|lavator(?:y|ies)|sinks?|"
                           r"drains?|smoke\s+detectors?|detectors?|speakers?|data\s+(?:drops?|outlets?)|jacks?|doors?|windows?|"
                           r"markers?|symbols?|tags?|pendants?|chandeliers?|downlights?|[A-Z]{1,4}-?\d{1,3}[A-Z]?)\b", re.I)
SHEET = re.compile(r"\b(?:which|what)\s+(?:sheets?|drawings?|page)\b|\bsheet\s+(?:list|index)\b|\bdrawing\s+(?:list|index)\b|"
                   r"\blist\s+(?:all\s+)?(?:of\s+)?the\s+(?:[\w-]+\s+){0,2}(?:sheets|drawings)\b|\bwhat\s+sheets?\b|"
                   r"\bwhere\s+(?:is|are|can\s+i\s+find)\s+the\s+(?:[\w-]+\s+){0,3}(?:plans?|rcp|reflected\s+ceiling\s+plan|"
                   r"elevations?|details?|sections?|schedules?|legend)\b|\bhow\s+many\s+sheets\b", re.I)
# presence of a discipline, a plan type or a sheet number in the set ("are there civil sheets", "is C-101 included")
SHEET_PRESENCE = re.compile(r"\b(?:is|are)\s+there\s+(?:an?\s+|any\s+)?(?:(?!(?:on|in|at|of|for|per)\b)[\w-]+\s+){0,3}(?:sheets?|drawings?|plans?|pages?)\b|"
                   r"\b(?:does|do)\s+(?:the|this|these|our)\s+(?:set|drawings|package|plans?|documents)\s+(?:have|include|contain|show)\b|"
                   r"\b(?:civil|landscape|landscaping|survey|structural|architectural|mechanical|plumbing|electrical|"
                   r"fire\s+protection|telecom\w*|interiors?|life\s+safety)\s+(?:sheets?|drawings?|pages?|set)\b|"
                   r"\bsheet\s+[A-Z]{1,4}[-. ]?\d{1,3}(?:\.\d{1,2})?[A-Z]?\b|\bdetail\s+\d{1,2}\s*/\s*[A-Z]{1,4}[-. ]?\d|"
                   r"\b(?:sheets?|drawings?|plans?)\b.{0,40}\b(?:in|included\s+in|part\s+of|missing\s+from)\s+(?:the|this)\s+"
                   r"(?:set|package)\b", re.I)
_Q = r"^\s*(?:what(?:'s| is| are)?|whats|where(?:'s| is| are)?|which|tell me (?:about|everything about)|show me|describe|look up|lookup|info on|details? (?:on|for)|give me)\b"
_MARK = r"([A-Z]{1,5}(?:-|\s)?\d{1,3}[A-Z]{0,3}|[A-Z]{1,4}\([A-Z0-9]{1,3}\))"
_DOOR = re.compile(r"\b(?:door|dr\.?)\s*(?:no\.?\s*|#\s*|mark\s+)?([A-Z]{0,3}-?\d{1,4}[A-Z]{0,2}(?:-\d+)?)\b", re.I)
_DOORS = re.compile(r"\bdoors\s+(?:no\.?\s*|#\s*)?([A-Z]{0,3}-?\d{1,4}[A-Z]?\s*(?:-|–|to|thru|through|and|,)\s*[A-Z]{0,3}-?\d{1,4}[A-Z]?)", re.I)
_ROOM_NO = re.compile(r"\b(?:room|rm\.?|space|office|suite|classroom|lab)s?\s*#?\s*([A-Z]{0,3}-?\d{2,4}[A-Z]?)\b|"
                      r"\b([A-Z]{1,3}-?\d{2,4}[A-Z]?)\s*(?:-|–|to|thru|through)\s*([A-Z]{1,3}-?\d{2,4}[A-Z]?)\b|"
                      r"(?<![\w-])([A-Z]{1,2}\d{3}[A-Z]?)(?![\w-])", re.I)
_MARK_Q = re.compile(_Q + r"\s+(?:the\s+)?(?:(?:light(?:ing)?\s+)?(?:fixture\s+)?(?:mark|code|tag|finish|fixture|type|item|unit|equipment)\s+)?" + _MARK +
                     r"\s*(?:\?|$|\b(?:used|located|shown|drawn|defined|specified|on the plans|in the set|mean|stand for|for|"
                     r"product|ceiling tile|tile|carpet|fixture|light|unit|finish|material|paint|base|water closet|lavatory|"
                     r"sink|fan|pump|heater|panel)\b)", re.I)
_TYPE_MARK = re.compile(r"\b(?:fixture|light(?:ing)?\s+fixture|luminaire|door|frame|window|panel|unit|equipment|air\s+device|"
                        r"diffuser)?\s*type\s+(?!(?:at|in|on|to|the|with|by|from|near|used|shown)\b)"
                        r"([A-Z]{1,3}\d{0,2}[A-Z]?)\b(?!\s+(?:of|and|for|is|are))", re.I)
_HW_SET = re.compile(r"\b(?:hardware|hdwr?|hw)\s*(?:set|group)?\s*(?:no\.?|#)?\s*(\d{1,3}(?:\.\d{1,2})?[A-Z]?)\b|"
                     r"\b(?:set|group)\s*(?:no\.?|#)\s*(\d{1,3}(?:\.\d{1,2})?[A-Z]?)\b", re.I)
_MARK_ANY = re.compile(r"\b(?:mark|code|tag)\s+" + _MARK + r"\b", re.I)
_FAMILY = re.compile(r"\b(?:the\s+)?(LVT|VCT|CPT|CPTT|ACT|RB|PTF|PTL|PWT|QTZ|WD|SV|RT|EPX|SC|CT|PL|SS|GWB|FRP|CSL)\b"
                     r"(?:\s+(?:product|tile|ceiling\s+tile|carpet|finish|material|base|paint|sealer))?", re.I)
_CODE_TOKEN = re.compile(r"(?<![\w-])([A-Z]{1,5}-?\d{1,3}[A-Z]{0,3}|[A-Z]{1,4}\s\d{1,2})(?![\w-])")
# a code as a person types it: EUH-1, EUH1, WC-1LA, or capitals and a number apart (EUH 1); never two number groups (A-1-1)
_ONE_CODE = re.compile(r"(?<![\w-])([A-Z]{1,5}-\d{1,3}[A-Z]{0,3}|[A-Z]{2,5}\d{1,3}[A-Z]{0,3}|"
                       r"(?!(?:ROOM|TYPE|LEVEL|NOTE|PAGE|AREA|UNIT|DOOR|SET|ZONE|WING|PHASE|ALT|ITEM|DETAIL|SHEET|STEP|"
                       r"FLOOR|BLDG|SUITE|GRID|LINE|PART|DIV|SEC|NO|OF|ON|IN|AT|TO)\s)[A-Z]{2,4}\s\d{1,2}[A-Z]?)(?![\w-])")
_STOP_MARKS = {"L1", "L2", "L3", "L4", "B1"}
_ALL_ROOMS = re.compile(r"\b(?:each|every|all(?:\s+the)?)\s+rooms?\b|\bthe\s+rooms\b|\broom\s+by\s+room\b|\bper\s+room\b", re.I)
_GENERIC_ROOM_Q = re.compile(r"^what\s+(?:are|is)\s+the\s+(?:room\s+)?(?:ceiling\s+heights?|ceilings?|ceiling\s+types?|room\s+areas?|"
                             r"room\s+finishes|finishes|floor\s+finishes)\s*\??$", re.I)
# a word for a room kind followed by what is IN it is not the room ("toilet partitions", "toilet accessories")
_NOT_A_ROOM = re.compile(r"\btoilet\s+(?:partitions?|accessor\w+|paper|seats?|compartments?)\b|\boffice\s+(?:space|set|furniture)\b", re.I)


# ── quantity intent (2026-10-28) ──
# A quantity of work ("ceiling area per room", "how much paint for room 106", "how many SF of ACT", "LF of base") is
# measured, never recited: when nothing measured for that scope is in the record (canvas quantities), the ask is a
# takeoff request; when measured quantities exist the record answers them. It needs a quantity word AND a scope of work
# (a finish, a material, a trade's surface). A count of scheduled rows ("how many doors are scheduled") has no quantity
# word and stays a schedule lookup; a printed fact ("building area", "how big is the building", "gross floor area") or a
# room's own printed area ("the room areas") names no scope of work and stays a lookup; a value printed in a schedule or
# legend ("the SF on the finish schedule"), a type or a height is a recital, not a measurement.
_QTY_WORDS = re.compile(r"\bhow\s+much\b|\bareas?\b|\bsf\b|\bsq\.?\s*f(?:ee)?t\b|\bsquare\s+(?:f(?:ee|oo)t(?:age)?|yards?)\b|"
                        r"\bsy\b|\blf\b|\blin(?:ear|eal)\s+f(?:ee|oo)t(?:age)?\b|\bfootage\b|\bquantit(?:y|ies)\b|\bgallons?\b|"
                        r"\bamount\s+of\b|\bhow\s+many\s+(?:sf|lf|sy|square|linear|lineal|gallons|feet|yards|rolls|boxes|"
                        r"cartons|sheets\s+of|pails|buckets)\b", re.I)
# (scope, words, unit): the scope of work a quantity is of; the first that matches names it
QTY_SCOPES = (
    ("ceiling", re.compile(r"\b(?:ceilings?|clg|act|acoustical(?:\s+(?:ceiling|tile|panel)s?)?|soffits?|rcp)\b", re.I), "sf"),
    ("paint", re.compile(r"\b(?:paint(?:ed|ing|s)?|primer|coatings?|repaint\w*)\b", re.I), "sf"),
    ("base", re.compile(r"\b(?:base(?:board)?s?|cove\s+base|rubber\s+base|wall\s+base)\b", re.I), "lf"),
    ("wall", re.compile(r"\b(?:walls?|wall\s*cover\w*|wallcovering|wainscot\w*|frp|drywall|gypsum|gyp|gwb|partitions?)\b", re.I), "sf"),
    ("floor", re.compile(r"\b(?:floors?|flooring|carpet(?:\s+tiles?)?|lvt|vct|lvp|tiles?|resilient|epoxy|sealed\s+concrete|"
                         r"terrazzo|sheet\s+vinyl)\b", re.I), "sf"),
    ("roof", re.compile(r"\b(?:roofs?|roofing|membrane|epdm|tpo|shingles?)\b", re.I), "sf"),
    ("framing", re.compile(r"\b(?:framing|studs?)\b", re.I), "lf"),
    ("insulation", re.compile(r"\b(?:insulation|batts?)\b", re.I), "sf"),
    ("trim", re.compile(r"\b(?:transitions?|reducers?|thresholds?|trim|casings?)\b", re.I), "lf"),
)
# words naming a level or a sheet, not a floor finish ("second-floor offices", "floor 2", "the floor plan")
_LEVEL_WORDS = re.compile(r"\b(?:first|second|third|fourth|fifth|sixth|ground|upper|lower|main|top|basement|mezzanine|"
                          r"\d+(?:st|nd|rd|th)?)[\s-]+floors?\b|\bfloors?\s+(?:\d+|one|two|three|four|five|six)\b|"
                          r"\bfloor\s+plans?\b|\bfloor[\s-]+to[\s-]+(?:floor|ceiling)\b", re.I)
_PRINTED_AREA = re.compile(r"\b(?:gross|net|building|code|allowable|tabular|occupiable|site|lot)\s+(?:floor\s+)?(?:areas?|sf|square)\b|"
                           r"\bfloor\s+area\s+ratio\b|\bhow\s+big\b", re.I)
_RECITAL = re.compile(r"\bschedul\w*|\blisted\b|\bprinted\b|\blegend\b|\bheights?\b|\btypes?\b", re.I)


def quantity_scope(text: str) -> tuple[str, str] | None:
    """(scope, unit) when the request asks for a measured quantity of a scope of work, else None (see QTY_SCOPES)."""
    probe = _LEVEL_WORDS.sub(" ", " ".join(str(text or "").split()))
    if not _QTY_WORDS.search(probe) or _PRINTED_AREA.search(probe) or _RECITAL.search(probe):
        return None
    for scope, rule, unit in QTY_SCOPES:
        if rule.search(probe):
            return scope, unit
    return None


# what needs the drawing's graphics, not its text: a detail's or section's layers, an assembly's build-up, a symbol or
# hatch whose meaning no legend prints. The record indexes text; it cannot answer these from what it holds.
GRAPHIC = re.compile(r"\bbuild[\s-]?ups?\b|\blayers?\b|\b(?:wall|roof|floor|ceiling|partition)\s+(?:assembl(?:y|ies)|sections?)\b|"
                     r"\b(?:building|typical)\s+sections?\b|\bsection\s+(?:cut|view|detail)s?\b|\bdetails?\s+\d|"
                     r"\b\d{1,2}\s*/\s*[A-Z]{1,3}-?\d{1,3}(?:\.\d{1,2})?\b|\bin\s+(?:the|that|this)\s+detail\b|"
                     r"\bwhat\s+(?:does|do)\s+(?:the|this|that|these|those)\s+(?:[\w-]+\s+){0,2}(?:symbols?|hatch\w*|patterns?)\s+mean\b|"
                     r"\b(?:symbols?|hatch\w*|patterns?)\s+(?:means?|stands?\s+for|represents?)\b|"
                     r"\bhow\s+is\s+(?:it|the\s+[\w\s]{2,30}?)\s+(?:built|assembled|detailed|constructed)\b", re.I)
# what a detail / section / elevation shows, or how an item is built or installed: a reading of the drawing, never a
# takeoff, whatever trade words it uses
CONSTRUCTION = re.compile(
    r"\bwhat\s+(?:does|do|is|are)\s+(?:the\s+|this\s+|that\s+)?(?:[\w/.-]+\s+){0,5}(?:details?|sections?|elevations?|"
    r"diagrams?|views?)\s+(?:show|shown|depict|depicted|call(?:ed)?\s+out|indicate|illustrate)\w*\b|"
    r"\b(?:details?|sections?|elevations?)\s+(?:\S+\s+){0,6}(?:shows?|depicts?|calls?\s+out|illustrates?)\b|"
    r"\b(?:shown|called\s+out|depicted)\s+(?:in|on)\s+(?:the\s+)?(?:[\w/.-]+\s+){0,3}(?:details?|sections?|elevations?)\b|"
    r"\bhow\s+(?:is|are|will|should)\s+(?:the\s+)?[\w\s/-]{2,40}?\s+(?:be\s+)?(?:built|constructed|assembled|installed|"
    r"attached|anchored|fastened|framed|supported|mounted|flashed|terminated|detailed)\b|"
    r"\bwhat\s+(?:is|are)\s+(?:the\s+)?[\w\s/-]{2,40}?\s+made\s+of\b|\b(?:construction|composition|make-?up)\s+of\s+the\b", re.I)
MATERIAL_Q = re.compile(r"^(?:what|which|who|where)\b.{0,80}?\b(?:is|are|was|were|be)\s+(?:used|specified|required|provided|"
                        r"installed|furnished|called\s+for|shown|scheduled|indicated|noted|needed|allowed|permitted)\b|"
                        r"^(?:what|which)\s+(?:kind|type|sort|brand|make|manufacturer|model)\s+of\b|"
                        r"^who\s+(?:provides|furnishes|supplies|installs)\b|"
                        r"^(?:what|which)\b.{0,60}?\bgo(?:es)?\s+(?:in|on|at|into|under|over|behind|between|around)\b", re.I)
# an explicit quantity or takeoff ask: the only questions that may start a takeoff
EXPLICIT_TAKEOFF = re.compile(r"\btake\s*-?\s*offs?\b|\btakeoffs?\b|\bmeasure\b|\bquantif\w+|\bhow\s+(?:much|many)\b|"
                              r"\bquantit(?:y|ies)\b|\b(?:sf|lf|sy)\b|\bsquare\s+f(?:ee|oo)t\w*|\blinear\s+f(?:ee|oo)t\w*|"
                              r"\bcount\b", re.I)
_DETAIL_REF = re.compile(r"\b(?:detail\s+)?(\d{1,2})\s*/\s*([A-Z]{1,3}-?\d{1,3}(?:\.\d{1,2})?[A-Z]?)\b|"
                         r"\bdetail\s+([A-Z0-9]{1,4})\s+(?:on|of)\s+([A-Z]{1,3}-?\d{1,3}(?:\.\d{1,2})?[A-Z]?)\b", re.I)
_SHEET_REF = re.compile(r"(?<![\w/-])([A-Z]{1,3}-?\d{3}(?:\.\d{1,2})?[A-Z]?|[A-Z]{1,2}-?\d\.\d{1,2}[A-Z]?)(?![\w-])")


def graphic_ref(text: str) -> str:
    """The detail or sheet a graphics question names ("detail 5/A-501", "detail B on A5.1", "on A-301"), else ""."""
    m = _DETAIL_REF.search(text or "")
    if m:
        return f"detail {m.group(1) or m.group(3)} on {(m.group(2) or m.group(4)).upper()}"
    m = _SHEET_REF.search(text or "")
    return f"sheet {m.group(1)}" if m else ""


def _clean(message: str) -> str:
    text = " ".join(str(message or "").split())
    prev = None
    while prev != text:
        prev = text
        text = _PREFIX.sub("", text, count=1)
    return text


def _topic(text: str) -> str:
    hits = [name for name, rule in _TOPIC_WORDS if rule.search(text)]
    if not hits:
        return ""
    finish = [h for h in hits if h in _FINISH_TOPICS]
    if hits[0] in _FINISH_TOPICS and len(set(finish)) > 1:
        return "finish"           # "the floor tile and base": the finishes as a whole
    return hits[0]


def _marks_in(text: str) -> list[str]:
    out = []
    for m in _CODE_TOKEN.finditer(text or ""):
        tok = m.group(1).upper().replace(" ", "-")
        if any(c.isdigit() for c in tok) and tok not in _STOP_MARKS and tok not in out:
            out.append(tok)
    for m in _TYPE_MARK.finditer(text or ""):
        tok = m.group(1).upper()
        if tok not in out and tok not in ("OF", "A", "IS"):
            out.append(tok)
    return out


def _count_marks(text: str) -> list[str]:
    """The marks a count names, without the sheet it names ("how many WC-1 on P-101": WC-1 only)."""
    return [m for m in _marks_in(text)
            if not re.search(r"\b(?:on|in|from|sheet|drawing|page)\s+(?:sheet\s+|drawing\s+)?#?\s*" + re.escape(m).replace(r"\-", "[-. ]?")
                             + r"(?![\w-])", text, re.I)]


def _room_named(text: str, vocab) -> bool:
    if _ROOM_NO.search(text) or _ALL_ROOMS.search(text):
        return True
    from project_record import resolve
    probe = _NOT_A_ROOM.sub(" ", text)
    low = probe.lower()
    for name in vocab or ():
        n = " ".join(str(name).split())
        if len(n) >= 4 and re.search(r"(?<![\w])" + re.escape(n.lower()) + r"(?:s|es)?(?![\w])", low):
            return True
        if len(n) == 3 and n.isupper() and re.search(r"(?<![\w])" + re.escape(n) + r"(?![\w])", probe):
            return True         # a short printed name only in capitals ("the IDF")
    return any(re.search(r"\b" + re.escape(w) + r"\b", low) for w in resolve._GROUP_WORDS if len(w) > 3)


# an item asked in a room: "what sink goes in the break room", "which light fixture is in office 204", "what kind of
# faucet is installed at the janitor closet". The item is a thing, never a finish or a property of the room.
_ITEM_IN_ROOM = re.compile(
    r"^(?:what|which|whats|what's)\s+(?:kind\s+of\s+|type\s+of\s+|sort\s+of\s+|make\s+(?:and\s+model\s+)?of\s+|model\s+of\s+|"
    r"brand\s+of\s+)?(?:the\s+|a\s+|an\s+)?(?P<item>[a-z][\w/-]*(?:\s+[a-z][\w/-]*){0,3}?)\s+"
    r"(?:(?:goes|go|is|are|will\s+be|should\s+be|gets?|to\s+be)\s+)?(?:(?:installed|used|located|provided|scheduled|"
    r"specified|shown|mounted|going)\s+)?(?:in|at|inside|for|serves?|serving|feeds?|feeding)\s+(?:the\s+)?"
    r"(?P<room>.{2,60}?)\s*\??$", re.I)
_NOT_AN_ITEM = re.compile(r"^(?:floor(?:ing)?|base(?:board)?|walls?|wall\s+finish|paint|colou?r|ceilings?|ceiling\s+height|"
                          r"finish(?:es)?|materials?|area|size|height|square\s+footage|room|rooms|level|doors?|door\s+number|"
                          r"number|name|scope|work|demolition|carpet|tile|lvt|vct|act|is|are|goes|happens|there|it|that|"
                          r"this|else|everything|all)$", re.I)


def item_in_room(text: str, vocab=None) -> tuple[str, str] | None:
    """(item, room) when the question asks what item is in / goes in a room, else None."""
    m = _ITEM_IN_ROOM.match(" ".join(str(text or "").split()))
    if not m:
        return None
    item, room = m.group("item").strip(), m.group("room").strip()
    words = [w for w in item.split() if w.lower() not in ("kind", "type", "of", "the")]
    if not words or _NOT_AN_ITEM.match(" ".join(words)) or any(_NOT_AN_ITEM.match(w) for w in words) \
            or any(re.match(r"^(?:areas?|heights?|sizes?|numbers?|names?|finish(?:es)?|colou?rs?)$", w, re.I) for w in words):
        return None
    if not _room_named(room, vocab):
        return None
    return " ".join(words), room


def _classify(message: str, vocab=None) -> dict:
    """The deterministic class of a request (see the module doc). ``vocab``: the project's room names (so "main
    operations" is a room on that set), optional."""
    raw = " ".join(str(message or "").split())
    out = {"class": "other", "kind": "", "op": None, "arg": "", "args": {}, "topic": "", "write": False, "why": ""}
    if not raw:
        return out
    text = _clean(raw)
    # the request verb may lead a later sentence: "I added a Flooring work package. Derive the PTB-1 cove base from the
    # four restroom floors" (live 2026-11-07, Office Building proof: read as a room lookup, the base never ran)
    lead = _WRITE_LEAD.match(text) or next(
        (m for s in re.split(r"(?<=[.!;])\s+", text)[1:] if not s.rstrip().endswith("?")
         for m in [_WRITE_LEAD.match(_clean(s))] if m), None)
    question = bool(_QUESTION.search(text))
    # ── actions: an explicit verb ──
    if _RFI.search(text):
        return {**out, "class": "action", "kind": "rfi", "why": "rfi"}
    if lead or (not question and _WRITE_ANY.search(text)) or (question and re.match(r"^(?:can|could|would|will)\b", raw, re.I)
                                                               and _WRITE_ANY.search(text)):
        if _PRICE.search(text) and not re.search(_TAKE, text, re.I):
            return {**out, "class": "action", "kind": "price", "why": "price"}
        return {**out, "class": "action", "kind": "takeoff", "write": True, "why": "action verb"}
    if re.match(r"^(?:count|tally|total\s+up)\b", text, re.I):
        # "count the X" reads the counts already taken off; the takeoff itself is one click away
        return {**out, "class": "lookup", "kind": "count", "op": "count_facts", "arg": text,
                "args": {"marks": _count_marks(text)}, "why": "count verb (read the canvas counts)"}
    if _EDIT.match(text):
        return {**out, "class": "action", "kind": "edit", "write": True, "why": "edit verb"}
    if _PRICE.search(text):
        return {**out, "class": "action", "kind": "price", "why": "price"}
    from project_record.facts import ALT_ASK
    if ALT_ASK.search(text):
        # a bid alternate ("what's in alt 3", "add alternate no. 2 per the bid documents", "SF of shingles in alternate
        # 3"): the alternates as printed, with their scope lines; never the issue status, the bid package or a takeoff
        return {**out, "class": "lookup", "kind": "project_facts", "op": "project_facts", "arg": text,
                "args": {"topic": "alternate"}, "topic": "alternate", "why": "bid alternate"}
    qty = quantity_scope(text)
    if qty:
        # a quantity of work is a takeoff request unless the record holds a measured one (classify(project_id=...))
        return {**out, "class": "action", "kind": "quantity", "write": True, "topic": qty[0],
                "args": {"scope": qty[0], "unit": qty[1]}, "why": f"quantity of {qty[0]} ({qty[1]})"}
    if len(raw) > 300:
        return out
    # ── lookups ──
    if STATUS.match(text):
        return {**out, "class": "lookup", "kind": "status", "op": "project_status", "why": "status"}
    from project_record.notes import ask as note_ask
    if question or re.match(r"^(?:read|quote|show|give)\b", text, re.I):
        note = note_ask(text)
        if note is not None and (note["number"] or not [n for n, r in FACT_TOPICS if r.search(text)]):
            # what a keynote / general note / schedule note says: quoted word for word from the record, never paraphrased
            return {**out, "class": "lookup", "kind": "note", "op": "note_facts", "arg": text, "why": "note text"}
        from project_record.answers import levels_named
        if _KEYNOTES_OF_VIEW.search(text) and not _HOW_MANY.search(text) \
                and (levels_named(text, short=True) or re.search(r"\b(?:plans?|views?)\b", text, re.I)):
            # "what keynotes are on the second floor ceiling plan": the keynotes drawn in that view, word for word (a
            # sheet's keynote legend is shared by its views; never the legend recited as the view's)
            return {**out, "class": "lookup", "kind": "note", "op": "note_facts", "arg": text, "why": "keynotes of a view"}
    if (question or re.match(_Q, text, re.I)) and DEMO.search(text):
        # demolition / removal / existing conditions: their own topic (demolition plans, demolition notes and keynotes,
        # "remove" / "existing to remain"), read from the full text; never the finish schedule reader
        # the record's own demolition notes ride along (text_facts): tied to the room named, else every note naming it
        rm = _ROOM_NO.search(text)
        room = next((g for g in (rm.groups() if rm else ()) if g), "")
        return {**out, "class": "lookup", "kind": "demolition", "op": "text_search", "arg": text,
                "args": {"topic": "demolition", **({"room": room.upper()} if room else {})}, "topic": "demolition",
                "why": "demolition / existing conditions"}
    from project_record.printed import ASSEMBLY_ASK
    if (question or re.match(r"^(?:read|show|give|describe|tell)\b", text, re.I)) and ASSEMBLY_ASK.search(text) \
            and not _HOW_MANY.search(text) and not any(r.search(text) for n, r in FACT_TOPICS
                                                       if n not in ("roof", "scope", "area", "construction_type")):
        # a construction (a wall / roof / canopy / floor section, a detail): its printed layers from the sections and
        # details that title it, never a room's finishes or "not printed" while a sheet prints it
        ref = graphic_ref(text)
        return {**out, "class": "lookup", "kind": "assembly", "op": "assembly_facts", "arg": text, "why": "assembly",
                "args": {"graphics": True, **({"ref": ref} if ref else {})}}
    early = [n for n, r in FACT_TOPICS if n in _EARLY_FACTS and r.search(text)]
    if early and (question or re.match(_Q, text, re.I) or re.match(r"^(?:list|name|give|show)\b", text, re.I)) \
            and not _ROOM_NO.search(text) and not SHEET.search(text):
        topics = [n for n, r in FACT_TOPICS if r.search(text)]
        return {**out, "class": "lookup", "kind": "project_facts", "op": "project_facts", "arg": text,
                "args": {"topic": early[0], **({"topics": topics} if len(topics) > 1 else {})}, "topic": early[0],
                "why": f"project facts: {', '.join(topics)}"}
    doors = _DOORS.search(text)
    if doors:
        return {**out, "class": "lookup", "kind": "door", "op": "door_facts", "arg": doors.group(1), "why": "door range"}
    if SHEET.search(text) or (SHEET_PRESENCE.search(text) and not FACT_TOPICS[0][1].search(text)
                              and not _HOW_MANY.search(text)):
        return {**out, "class": "lookup", "kind": "sheet", "op": "sheet_facts", "arg": text, "why": "sheet"}
    hw = _HW_SET.search(text)
    if hw and not _HOW_MANY.search(text) and question:
        return {**out, "class": "lookup", "kind": "mark", "op": "lookup_mark", "arg": f"HW set {hw.group(1) or hw.group(2)}",
                "why": "hardware set"}
    place = _PLAN_PLACE.search(text)
    if PRODUCT_ASK.search(text) and not re.search(r"\bspec(?:ification)?s?\b|\bsection\s+\d|\bschedul", text, re.I) \
            and not _ONE_CODE.search(text) and not _HOW_MANY.search(text) and question \
            and not any(r.search(text) for _, r in FACT_TOPICS):
        # a product or system named in words ("the translucent panel system", "who makes the ACM panels"): every
        # printed mention of it, never a schedule that does not name it
        return {**out, "class": "lookup", "kind": "product", "op": "product_facts", "arg": text, "why": "product / system"}
    if _HOW_MANY.search(text) or re.match(r"^(?:list|name)\b", text, re.I) or SCHEDULE.search(text):
        sched = SCHEDULE.search(text) or _SCHED_COUNT.search(text)
        # "how many type A1 fixtures on E101" names a mark on a sheet (a count); "how many fixture types" asks the schedule
        typed = re.search(r"\btypes\b|\bsets?\b|\bkinds\b|\btype\b(?!\s+[A-Z]{0,4}-?\d)", text, re.I)
        if sched and not (place and not re.search(r"\bschedul", text, re.I) and not typed):
            want = ("types" if re.search(r"\btypes?\b|\bkinds?\b|\bmarks\b", text, re.I) else
                    "hardware" if re.search(r"\bhardware|\bhw\b", text, re.I) else
                    "count" if _HOW_MANY.search(text) else "rows")
            return {**out, "class": "lookup", "kind": "schedule", "op": "schedule_facts", "arg": text,
                    "args": {"want": want}, "why": "schedule"}
        from project_record.concepts import COUNT_RX
        from project_record.resolve import item_types as _item_types
        # a countable construction item named in the trade's words ("how many new manholes / cleanouts / hose bibbs"):
        # the callouts that state it, then its printed tags, then the takeoff offer (count_facts); an item type with its
        # own schedule (lintels, louvers, lockers) still reads that schedule, a civil structure is counted on the plans
        from project_record.concepts import find as _concepts_in
        named = [x for x in _concepts_in(text) if x["countable"]]
        counted = bool(named) and COUNT_RX.search(text) and (
            not _item_types(text) or _item_types(text)[0] == "site structure"
            or named[-1]["division"] in ("26", "27", "28"))    # "exit signs" are electrical devices, not signage
        if _HOW_MANY.search(text) and (_COUNT_THINGS.search(text) or place or counted):
            return {**out, "class": "lookup", "kind": "count", "op": "count_facts", "arg": text,
                    "args": {"marks": _count_marks(text)}, "why": "count on the plans (read)"}
    if SPEC.search(text):
        return {**out, "class": "lookup", "kind": "spec", "op": "spec_facts", "arg": text, "why": "spec"}
    inr = item_in_room(text, vocab)
    if inr:
        # an item asked in a room ("what sink goes in the break room"): the item's rows, the room only as location
        return {**out, "class": "lookup", "kind": "item", "op": "item_facts", "arg": text,
                "args": {"item": inr[0], "room": inr[1]}, "why": f"item in a room: {inr[0]} / {inr[1]}"}
    from project_record import resolve as _resolve
    if (question or re.match(_Q, text, re.I)) and _resolve.item_types(text):
        # an item type (lintels, louvers, toilet partitions, overhead doors, footings): its own schedule, never the door
        # schedule a door mark or room in the same question would pull in
        return {**out, "class": "lookup", "kind": "schedule", "op": "schedule_facts", "arg": text,
                "args": {"want": "rows"}, "why": f"item type: {_resolve.item_types(text)[0]}"}
    topic = _topic(text)
    m = _DOOR.search(text)
    if m and not re.search(r"\bdoors?\s+(?:schedule|types?|hardware)\b", text, re.I):
        return {**out, "class": "lookup", "kind": "door", "op": "door_facts", "arg": m.group(1).upper(), "why": "door mark"}
    rooms = _room_named(text, vocab)
    strong = _ranked_topics([n for n, r in FACT_TOPICS if n not in ("area", "scope") and r.search(text)], text)
    if strong and not _ROOM_NO.search(text):
        # a project fact named outright ("the floor live load for the elevated lab structure") is not a room's finish
        topics = [n for n, r in FACT_TOPICS if r.search(text)]
        return {**out, "class": "lookup", "kind": "project_facts", "op": "project_facts", "arg": text,
                "args": {"topic": strong[0], **({"topics": topics} if len(topics) > 1 else {})}, "topic": strong[0],
                "why": f"project facts: {', '.join(topics)}"}
    if rooms and (topic or question):
        args = {"topic": topic} if topic else {}
        num = _ROOM_NO.search(text)
        arg = text
        if num and num.group(1) and not re.match(r"\s*(?:-|–|to\b|thru\b|through\b|and\b|,)\s*[A-Z]{0,3}-?\d",
                                                   text[num.end():num.end() + 14], re.I):
            arg = num.group(1).upper()
        return {**out, "class": "lookup", "kind": "room", "op": "room_facts", "arg": arg, "args": args, "topic": topic,
                "why": "room"}
    for name, rule in FACT_TOPICS:
        if rule.search(text):
            topics = [n for n, r in FACT_TOPICS if r.search(text)]
            return {**out, "class": "lookup", "kind": "project_facts", "op": "project_facts", "arg": text,
                    "args": {"topic": name, **({"topics": topics} if len(topics) > 1 else {})}, "topic": name,
                    "why": f"project facts: {', '.join(topics)}"}
    if _GENERIC_ROOM_Q.match(text) and topic:
        return {**out, "class": "lookup", "kind": "room", "op": "room_facts", "arg": "all rooms", "args": {"topic": topic},
                "topic": topic, "why": "every room"}
    if re.match(_Q, text, re.I) or question:
        m = _MARK_Q.search(text) or _MARK_ANY.search(text) or (_TYPE_MARK.search(text) if re.match(_Q, text, re.I) else None)
        if m:
            return {**out, "class": "lookup", "kind": "mark", "op": "lookup_mark", "arg": m.group(1).upper().replace(" ", "-"),
                    "why": "mark"}
        codes = [c for c in _ONE_CODE.findall(text) if c.upper() not in _STOP_MARKS]
        if len(codes) == 1:
            return {**out, "class": "lookup", "kind": "mark", "op": "lookup_mark", "arg": codes[0].upper().replace(" ", "-"),
                    "why": "one code named"}
        if _EQUIPMENT.search(text) and not place:
            return {**out, "class": "lookup", "kind": "schedule", "op": "schedule_facts", "arg": text,
                    "args": {"want": "rows"}, "why": "scheduled equipment / openings"}
        fam = _FAMILY.search(text) if re.match(_Q, text, re.I) else None
        if fam:
            return {**out, "class": "lookup", "kind": "mark", "op": "lookup_mark", "arg": fam.group(1).upper(),
                    "why": "code family"}
    if rooms and re.match(r"^(?:tell|describe|show)\b", text, re.I):
        return {**out, "class": "lookup", "kind": "room", "op": "room_facts", "arg": text, "why": "room"}
    return out


_LOADS_NAMED = re.compile(r"\b(?:snow|wind|roof|floor|live|dead|seismic|lateral|ground\s+snow)\b[\w\s,/&-]{0,24}\bloads?\b|"
                          r"\bwind\s+speed\b|\bseismic\b|\bpsf\b|\b(?:wind|snow|rain|structural)\s+(?:design\s+)?"
                          r"(?:criteria|data|parameters)\b|\bframing\b|\bjoists?\b|\brafters?\b|\bstructural\s+(?:design|criteria)\b", re.I)


def _ranked_topics(strong: list[str], text: str) -> list[str]:
    """The fact topics a question names, the one it names specifically first: "the sprinkler design criteria" is the
    sprinkler topic (loads matched only the generic "design criteria")."""
    if "loads" in strong and len(strong) > 1 and not _LOADS_NAMED.search(text):
        strong = [t for t in strong if t != "loads"] + ["loads"]
    return strong


_INFO_QUESTION = re.compile(r"\?\s*(?:\S.*)?$|^\s*(?:what|which|where|why|how|who|whose|when|is|are|was|were|"
                            r"can\s+(?:we|i|they|the)|should|must|may|any|anything)\b|\b(?:requirements?|required|"
                            r"allowed|permitted|need(?:ed)?\s+to\s+be)\b", re.I)
_ACT_ASK = re.compile(r"^\s*(?:please\s+|ok(?:ay)?[,\s]+|now\s+|then\s+)*(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?)?"
                      r"(?:take\s*-?\s*off|takeoff|measure|count|trace|draw|add|create|make|put|place|delete|remove|"
                      r"change|set|update|rename|move|run|start|calculate|estimate|price|propose|mark|tag|apply|redo|"
                      r"undo|clear|export|build|generate)\b", re.I)
# a noun-phrase ask about a drawn or written item ("turf area base section at concrete edge"), not a quantity of it
_DOC_ITEM = re.compile(r"\b(?:sections?|details?|assembl(?:y|ies)|requirements?|notes?|specs?|specifications?|types?|"
                       r"materials?|sheets?|matrix|schedules?|mounted|mounting|installed|labell?ed|anchored|attached|"
                       r"flashed|supported|fastened|rated|listed|what|which)\b", re.I)
_QTY_ASK = re.compile(r"\bhow\s+(?:much|many|big|large|long)\b|\b(?:area|length|perimeter|footage)s?\s+of\b|\btotals?\b|\b(?:sf|lf|sy|cy|square\s+(?:feet|footage)|linear\s+(?:feet|footage)|"
                      r"quantit(?:y|ies)|takeoff|take\s*off)\b", re.I)
_PER_ITEM_ASK = re.compile(r"\bhow\s+many\b[^?.]{1,60}?\b(?:(?:does|do|should|must|will|would)\s+(?:each|every|a|an|one|the)\b"
                           r"[^?.]{0,40}\b(?:get|gets|have|has|need|needs|require|requires|take|takes|use|uses|receive)\b|"
                           r"(?:per|for\s+each|on\s+each|in\s+each|at\s+each)\s+(?!sheet|floor|level|page|plan|room\b)\w+)", re.I)
_NOT_A_NOUN_ASK = re.compile(r"^\s*(?:i|i'm|im|we|we're|let's|lets|can|could|would|will|please|thanks?|thank|ok(?:ay)?|"
                             r"yes|no|yeah|yep|nope|sure|great|cool|nice|perfect|awesome|good|fine|right|correct|wrong|"
                             r"done|got|looks?|sounds?|hi|hello|hey|go|do|stop|cancel|undo|redo|continue|try|that|this|it|"
                             r"you)\b", re.I)


def _NOUN_ASK(text: str) -> bool:
    """A contractor's noun-phrase ask ("column anchor rods - projection, washers, grout under the base plate"): short,
    no sentence of the person's own (no "I / we / can you / thanks"), with words to search for."""
    words = re.findall(r"[A-Za-z0-9][\w'/.-]*", text or "")
    return 2 <= len(words) <= 20 and not _NOT_A_NOUN_ASK.match(text or "") and not re.search(r"[.!]\s*\S", text or "")


# "which rooms have exposed painted ceilings", "what level 2 rooms get carpet flooring", "list the rooms with ACT ceilings"
FINISH_ROOM_FAMILY = (("ceiling", re.compile(r"\bceilings?\b|\bclgs?\b", re.I)),
                      ("floor", re.compile(r"\bfloor(?:s|ing)\b|\bfloor\s+finish(?:es)?\b", re.I)),
                      ("base", re.compile(r"\bbase(?:s|boards?)?\b", re.I)),
                      ("wall", re.compile(r"\bwalls?\b(?!\s+types?)|\bwallcoverings?\b", re.I)))
FINISH_ROOMS = re.compile(r"^(?:which|what|list|show(?:\s+me)?|name)\s+(?:all\s+)?(?:of\s+)?(?:the\s+)?(?:[\w'-]+\s+){0,6}?"
                          r"(?:rooms?|spaces?)\s+(?:(?:are|is)\s+)?(?:have|has|get|gets|receive|receives|with|got)\s+"
                          r"(?:an?\s+|the\s+)?(?:[\w'-]+\s+){0,5}?(?:ceilings?|clgs?|floor(?:s|ing)|floor\s+finish(?:es)?|"
                          r"base(?:s|boards?)?|walls?|wallcoverings?)\b\s*\??$", re.I)


def classify(message: str, vocab=None, project_id: str | None = None) -> dict:
    """The deterministic class of a request: {"class": lookup | action | other, "kind", "op", "arg", "args", "topic",
    "write", "why"} (see the module doc). ``vocab``: the project's printed room names, optional. ``project_id``: a
    quantity ask is answered from the record's measured quantities when it holds any for that scope (a lookup that
    never writes); without them, or without a project, it is a takeoff request."""
    c = _classify(message, vocab)
    raw = " ".join(str(message or "").split())
    if c["class"] == "action" and c["kind"] in ("edit", "takeoff", "quantity") \
            and (_INFO_QUESTION.search(raw) or (_NOUN_ASK(raw) and _DOC_ITEM.search(raw))) \
            and not _ACT_ASK.search(raw) and not _QTY_ASK.search(raw):
        # "can we use PVC for DWV inside?", "acoustical light fixtures in the teen area?", "do the rated walls need to
        # be labeled": a question about the documents, never an edit or a takeoff (indexer -> handoff audit: 7 of 10
        # questions with no hand-off were read as actions)
        c = {**c, "class": "other", "kind": "", "op": None, "arg": "", "args": {}, "topic": "", "write": False,
             "why": "a question, not a request to act"}
    if c["op"] == "count_facts" and _PER_ITEM_ASK.search(raw):
        # "how many fasteners does each sign get", "how many anchors per bracket": what the documents require of each
        # one, read from their text, never a count of drawn symbols (and never a takeoff offer)
        c = {**c, "class": "other", "kind": "", "op": None, "arg": "", "args": {}, "why": "per-item requirement"}
    if c["kind"] == "quantity" and project_id:
        scope = c["args"]["scope"]
        if recorded_quantities(project_id, scope):
            c = {**c, "class": "lookup", "op": "quantity_facts", "arg": _clean(" ".join(str(message or "").split())),
                 "write": False, "why": f"measured {scope} quantities in the record"}
    text = _clean(" ".join(str(message or "").split()))
    if project_id and c["op"] in ("room_facts", "lookup_mark", "door_facts") and _SHEET_ASK.match(text):
        # "what's on A251A": a sheet of this set the record holds no room, mark or door for is asked about as a sheet
        tok = _SHEET_ASK.match(text).group(1)
        if _is_sheet_not_entity(project_id, tok):
            c = {**c, "kind": "sheet", "op": "sheet_facts", "arg": text, "args": {}, "why": "a sheet of the set named"}
    if c["class"] == "action" and c["kind"] in ("takeoff", "quantity") and CONSTRUCTION.search(text) \
            and not EXPLICIT_TAKEOFF.search(text):
        # what a detail / section shows or how an item is built is a question about the drawing: never a takeoff
        # (run_takeoff only for an explicit quantity or takeoff ask)
        c = {**c, "class": "other", "kind": "", "write": False, "args": {}, "topic": "", "why": "construction question"}
    if c["op"] in (None, "text_search") and c["class"] != "action" and FINISH_ROOMS.search(text) \
            and not GRAPHIC.search(text) and not CONSTRUCTION.search(text):
        # "which first floor zone A rooms have exposed painted ceilings": the rooms the record ties a finish of that
        # family and description to (answers.finish_rooms), kept to the levels and zones asked
        fam = next(f for f, rx in FINISH_ROOM_FAMILY if rx.search(text))
        c = {**c, "class": "lookup", "kind": "room", "op": "finish_rooms", "arg": text, "args": {"family": fam},
             "topic": fam, "write": False, "why": f"rooms with a {fam} finish"}
    if c["class"] == "other" and MATERIAL_Q.search(text) and not GRAPHIC.search(text) and not CONSTRUCTION.search(text):
        # what an item is made of / what is used, required or provided, with no composite for it: read from the full
        # text (the model quotes the passages); never left to a trade route that would start a takeoff
        c = {**c, "class": "lookup", "kind": "text", "op": "text_search", "arg": text, "args": {}, "write": False,
             "why": "item / material question (full text)"}
    if project_id and c["class"] == "other" and (re.match(_Q, text, re.I) or "?" in text
                                                 or (c.get("why") == "a question, not a request to act")
                                                 or _NOUN_ASK(" ".join(str(message or "").split()))) \
            and not GRAPHIC.search(text) and not CONSTRUCTION.search(text):
        # a question about the project no route claims never goes to the model unguided: the project's own schedule
        # whose title or kind shares the question's distinctive words ("sprinkler heads" → SPRINKLER HEAD SCHEDULE),
        # else the gated full-text search for its subject (both with the relevance gate and its fallback)
        fall = _unrouted_question(project_id, text)
        if fall:
            c = {**c, **fall, "class": "lookup", "write": False}
    if (GRAPHIC.search(text) or CONSTRUCTION.search(text)) and c["class"] != "action" and c["op"] != "assembly_facts":
        # the drawing's graphics, not its text: the hand-off says so unless the record printed it (handoff_note)
        ref = graphic_ref(text)
        c["args"] = {**c["args"], "graphics": True, **({"ref": ref} if ref else {})}
        on_sheet = ref.rsplit(" ", 1)[-1].upper() if ref else ""
        if c["class"] == "other" or (on_sheet and (str(c.get("arg") or "").upper() == on_sheet
                                                   or c["op"] == "sheet_facts")):
            # searched in the record first (what is printed about it), then handed to the model with the limit stated;
            # "detail 5/A-501" names a sheet, not a mark, and asks what the detail shows, not whether the sheet exists
            c = {**c, "class": "lookup", "kind": "graphics", "op": "search_record",
                 "arg": on_sheet or text[:200], "why": "drawing graphics"}
    if project_id and c["class"] != "action":
        mark = scheduled_mark(project_id, text, c)
        if mark:
            # a fixture / equipment mark the record's schedules define, named in a question the words would send to a
            # room, an item type, a schedule, a project fact or nowhere: that mark's rows on every schedule first
            c = {**c, "class": "lookup", "kind": "mark", "op": "lookup_mark", "arg": mark,
                 "args": {k: val for k, val in c["args"].items() if k in ("graphics", "ref")},
                 "why": f"a scheduled mark named ({c['why'] or 'unclassified'})"}
    if project_id and c["op"] in ("room_facts", "lookup_mark", "door_facts"):
        # "S1.3A - is that the zone A or zone B roof framing?": the mark read ("S1") is part of a sheet number of this
        # set that no room, mark or door carries — the question is about that sheet
        arg = re.sub(r"[^A-Z0-9]", "", str(c.get("arg") or "").upper())
        for tok in re.findall(r"(?<![\w.-])[A-Z]{1,3}-?\d{1,3}(?:\.\d{1,2})?[A-Z]?(?![\w-])", text.upper()):
            flat = re.sub(r"[^A-Z0-9]", "", tok)
            if arg and flat != arg and flat.startswith(arg) and _is_sheet_not_entity(project_id, tok):
                c = {**c, "kind": "sheet", "op": "sheet_facts", "arg": text, "args": {},
                     "why": f"a sheet of the set named ({tok}), not the mark {c.get('arg')}"}
                break
    if project_id and c["op"] == "schedule_facts" and (c.get("args") or {}).get("want") == "count" \
            and not re.search(r"\bschedul", text, re.I):
        # "how many W2 windows": types a drawn "WINDOW TYPES" view defines (no schedule does) are counted by their
        # printed tags, never answered from a schedule the set does not have
        try:
            from project_record.answers import type_view_ask
            typed = type_view_ask(project_id, text)
        except Exception:   # noqa: BLE001 - the words decide
            typed = None
        if typed is not None:
            c = {**c, "kind": "count", "op": "count_facts", "arg": text, "args": {"marks": typed},
                 "why": "count of types a drawn types view defines (read)"}
    if c["op"] == "lookup_mark":
        from project_record.answers import family_of
        fam = family_of(_clean(" ".join(str(message or "").split())))
        if fam:
            c["args"] = {**c["args"], "family": fam}
    if c["op"] in COMPOUND_OPS and COMPOUND.search(_clean(" ".join(str(message or "").split()))):
        # "how many C3 in the classrooms and how many D in the lab": one composite answers one part; the model gets
        # it with the rest of the question instead of a code reply that drops the second ask
        c["args"] = {**c["args"], "compound": True}
    return c


_ANY_MARK = re.compile(r"(?<![\w-])([A-Z]{1,5}[-‐-―]?\d{1,3}[A-Z]{0,3}(?:-\d{1,3}[A-Z]?){0,2}|\d{1,2}[A-Z]{1,4}\d{0,2}[A-Z]?)(?![\w-])", re.I)
_MARK_OVERRIDES = ("room_facts", "schedule_facts", "project_facts", None)
_MARKS: dict = {}


def _record_marks(project_id: str) -> tuple[set, set]:
    """(code keys the record's schedules define or its plans draw, room / opening / sheet keys), cached per record."""
    rec = _record_doc(project_id)
    stamp = id(rec)
    got = _MARKS.get(project_id)
    if got and got[0] == stamp:
        return got[1], got[2]
    from project_record.schema import canonical
    E = rec.get("entities") or {}
    codes, other = set(), set()
    for k, e in E.items():
        kind = e.get("kind")
        if kind == "code" and not (e.get("facts") or {}).get("type_kind"):
            codes.add(canonical(str(e.get("key") or "").split("@")[0]))
        elif kind in ("room", "opening"):
            other.add(canonical(str(e.get("key") or "").split("@")[0]))
        elif kind == "sheet":
            other.add(canonical((e.get("facts") or {}).get("number")))
    if len(_MARKS) >= 8:
        _MARKS.clear()
    _MARKS[project_id] = (stamp, codes, other)
    return codes, other


def scheduled_mark(project_id: str, text: str, c: dict) -> str:
    """The one fixture / equipment mark a question names that the record holds as a code (and not as a room, a door or a
    sheet number), when the words alone sent it elsewhere: a room ("which toilet is WC-1"), an item type ("the hand
    dryer HD-1"), a whole schedule ("WH-1 in the plumbing schedule"), a project fact ("the GPM of WH-1") or nowhere
    ("what is WC-1LA"). Counts, sheets, doors, specs and notes keep their own answers; so do asks for a whole schedule's
    types or counts."""
    if c.get("op") not in _MARK_OVERRIDES or c.get("op") == "lookup_mark":
        return ""
    if c.get("op") == "schedule_facts" and (c.get("args") or {}).get("want") not in (None, "", "rows"):
        return ""
    if c.get("op") is None and not (_QUESTION.search(text) or re.match(_Q, text, re.I)):
        return ""
    if _HOW_MANY.search(text):
        return ""
    from project_record.schema import canonical
    try:
        codes, other = _record_marks(project_id)
    except Exception:   # noqa: BLE001 - no record: the words decide
        return ""
    if not codes:
        return ""
    found = []
    for m in _ANY_MARK.finditer(text):
        tok = m.group(1).upper()
        key = canonical(tok)
        if not re.search(r"[A-Z]", key) or key in _STOP_MARKS or key in other:
            continue
        if re.search(r"\b(?:on|in|from|sheet|drawing|page)\s+(?:sheet\s+|drawing\s+)?#?\s*$", text[:m.start()], re.I) and \
                key in other:
            continue
        if key in codes and tok not in found:
            found.append(tok)
    if c.get("op") == "room_facts" and _ROOM_NO.search(text) and any(
            canonical(g) in other for g in _ROOM_NO.search(text).groups() if g):
        return ""          # a room the record holds is named too: the room answers (its finishes name the code)
    return found[0] if len(found) == 1 else ""


_SHEET_ASK = re.compile(r"^\s*(?:what(?:'s|\s+is|\s+are)?|whats|tell\s+me\s+about|describe|show\s+me|what\s+does)\s+"
                        r"(?:(?:on|in)\s+)?(?:the\s+)?(?:sheet|drawing|page)?\s*([A-Z]{1,4}[-. ]?\d{1,4}(?:[.\-]\d{1,3}){0,2}[A-Z]{0,2})"
                        r"\s*(?:show|contain|have|include)?\s*\??\s*$", re.I)


def _is_sheet_not_entity(project_id: str, tok: str) -> bool:
    """A sheet number of this set that no room, mark or door of the record carries."""
    rec = _record_doc(project_id)
    E = rec.get("entities") or {}
    if not E:
        return False
    from project_record.schema import canonical
    key = canonical(tok)
    if any(k in E for k in (f"room:{key}", f"opening:{key}", f"code:{key}")):
        return False
    from project_record.inventory import number_of
    return any(e.get("kind") == "sheet" and key in {canonical((e.get("facts") or {}).get("number")),
                                                    canonical(number_of(e.get("facts") or {}))} - {""} for e in E.values())


COMPOUND = re.compile(r"\b(?:and|also|plus)\s+(?:how|what(?:'s)?|which|where|is|are|does|do)\b|\?\s*\S", re.I)
COMPOUND_OPS = ("count_facts", "room_facts", "lookup_mark", "door_facts", "sheet_facts", "project_facts", "spec_facts",
                "note_facts", "assembly_facts", "product_facts", "item_facts", "finish_rooms")


def write_allowed(message: str, project_id: str | None = None) -> bool:
    """A takeoff / pencil write may start this turn: an explicit action verb, a quantity of work nothing measured in the
    record answers yet, or a request the classifier does not claim as a lookup. Never on a lookup."""
    c = classify(message, project_id=project_id)
    return bool(c["write"]) or c["class"] == "other"


_DOC: dict = {}



def _unrouted_question(project_id: str, text: str) -> dict:
    """The record route for a project question no rule claims (see classify): {} when it names no subject."""
    from agent_v2 import textsearch
    subject = subject_terms(text, {"op": "", "arg": text, "args": {}}, project_id)
    words = [w for w in subject.get("words") or [] if len(w) > 2]
    if not words and not subject.get("marks"):
        return {}
    stems = {textsearch._stem(w.upper())[:5] for w in words}
    doc = _record_doc(project_id)
    ents = (doc.get("entities") or {}) if isinstance(doc, dict) else {}
    for e in (ents.values() if isinstance(ents, dict) else ents):
        if e.get("kind") != "schedule":
            continue
        f = e.get("facts") or {}
        title = " ".join(str(f.get(k) or "") for k in ("title", "kind")).upper().replace("_", " ")
        have = {textsearch._stem(t)[:5] for t in re.findall(r"[A-Z]{3,}", title) if t not in ("SCHEDULE", "TABLE", "LIST")}
        if stems & have:
            return {"kind": "schedule", "op": "schedule_facts", "arg": text, "args": {},
                    "why": "a project question naming a scheduled item (no rule claimed it)"}
    return {"kind": "text", "op": "text_search", "arg": text, "args": {},
            "why": "a project question no rule claimed: the full text for its subject"}

def _record_doc(project_id: str) -> dict:
    """The project's record as stored (cached per record file, like ``vocab``); {} when there is none."""
    try:
        import store
        from project_record import record_path, storage
        path = record_path(store.PROJECTS_DIR / project_id)
        if not path.exists():
            return {}
        stamp = path.stat().st_mtime
        got = _DOC.get(project_id)
        if got and got[0] == stamp:
            return got[1]
        doc = storage.load(path.parent.parent) or {}
        if len(_DOC) >= 8:
            _DOC.clear()       # a few projects at a time: records are large
        _DOC[project_id] = (stamp, doc)
        return doc
    except Exception:   # noqa: BLE001 - no record: nothing is measured
        return {}


def _condition_text(e: dict) -> str:
    f = e.get("facts") or {}
    return " ".join(str(x) for x in (e.get("label"), f.get("code"), f.get("trade"), f.get("flooring_type")) if x)


def recorded_quantities(project_id: str, scope: str, rec: dict | None = None) -> list[dict]:
    """The canvas quantities the record holds for a scope of work (QTY_SCOPES): each condition whose name, code or trade
    names the scope, with its measured value per sheet and whether a person accepted it. Empty when nothing is
    measured for it."""
    rec = _record_doc(project_id) if rec is None else rec
    E = rec.get("entities") or {}
    rule = next((r for name, r, _ in QTY_SCOPES if name == scope), None)
    if rule is None or not E:
        return []
    by_cond: dict = {}
    for lk in (rec.get("links") or {}).values():
        if lk.get("rel") == "measured_as":
            by_cond.setdefault(lk["from"], []).append(lk["to"])
    out = []
    for eid, e in E.items():
        if e.get("kind") != "condition" or not rule.search(_condition_text(e)):
            continue
        for qid in by_cond.get(eid, []):
            q = E.get(qid) or {}
            f = q.get("facts") or {}
            if not f.get("value"):
                continue
            out.append({"condition": e.get("label") or eid, "code": (e.get("facts") or {}).get("code") or "",
                        "value": f.get("value"), "unit": f.get("unit"), "status": f.get("status"),
                        "sheet_id": (q.get("sheet_ids") or [""])[0], "shapes": f.get("shapes")})
    return out


def quantity_facts(project_id: str, query: str, scope: str, unit: str = "") -> dict:
    """The measured quantities of a scope of work the record holds (canvas conditions, per sheet): status ok with them,
    or not_taken_off (the takeoff is the next step, offered, never started here)."""
    rec = _record_doc(project_id)
    rows = recorded_quantities(project_id, scope, rec)
    from project_record.inventory import number_of
    number = {k[6:]: number_of(e.get("facts") or {}) or k[6:] for k, e in (rec.get("entities") or {}).items()
              if e.get("kind") == "sheet"}
    for r in rows:
        r["sheet"] = number.get(r["sheet_id"], r["sheet_id"])
    out = {"query": query, "scope": scope, "unit": unit, "quantities": rows,
           "looked_in": ["takeoff conditions on the canvas and their measured quantities"], "sources": []}
    if rows:
        out["status"] = "ok"
    else:
        out["status"] = "not_taken_off"
        out["say"] = f"Nothing is measured for the {scope} yet."
        out["missing"] = [f"no takeoff condition on the canvas holds a measured {scope} quantity"]
    return out


_VOCAB: dict = {}


def vocab(project_id: str) -> list[str]:
    """The project's printed room names (record rooms), cached per record file: lets "main operations" or "boardroom"
    be a room on the set that prints it."""
    try:
        import store
        from project_record import record_path
        path = record_path(store.PROJECTS_DIR / project_id)
        stamp = path.stat().st_mtime
    except Exception:   # noqa: BLE001 - no record: the generic room words only
        return []
    got = _VOCAB.get(project_id)
    if got and got[0] == stamp:
        return got[1]
    try:
        from project_record import storage
        rec = storage.load(path.parent.parent) or {}
        names = sorted({" ".join(str(e["facts"].get("name") or "").split()) for e in (rec.get("entities") or {}).values()
                        if e.get("kind") == "room" and e["facts"].get("name")})
    except Exception:   # noqa: BLE001
        names = []
    _VOCAB[project_id] = (stamp, names)
    return names


def intent(message: str, project_id: str | None = None) -> dict | None:
    """{"op", "arg"[, "args"]} for a lookup the record answers, else None (an action or anything else)."""
    c = classify(message, vocab(project_id) if project_id else None)
    if c["class"] != "lookup" or not c["op"]:
        return None
    out = {"op": c["op"], "arg": c["arg"]}
    if c["args"]:
        out["args"] = dict(c["args"])
    return out


HANDOFF_HEAD = ("[OpenTakeoff server record of what the server already ran for THIS message before handing it to you "
                "- not written by you or the person. The panel already shows these steps; never contradict them. "
                "Never copy this record into a reply.]")


def procedure_ready(project_id: str) -> bool:
    """The project has a record the fixed takeoff procedures (procedures.engine) can run on."""
    import os

    import store
    if os.environ.get("OTP_PROCEDURES", "on").lower() in ("0", "off", "false") or not store.is_safe_id(project_id or ""):
        return False
    try:
        from project_record import record_path
        return record_path(store.PROJECTS_DIR / project_id).exists()
    except Exception:   # noqa: BLE001
        return False


ARG_NAME = {"lookup_mark": "mark", "room_facts": "room", "door_facts": "door", "project_status": None,
            "schedule_facts": "query", "count_facts": "query", "sheet_facts": "query", "project_facts": "topic",
            "spec_facts": "query", "quantity_facts": "query", "search_record": "text", "note_facts": "query",
            "text_search": "query", "assembly_facts": "query", "product_facts": "query", "item_facts": "query",
            "finish_rooms": "query"}


def answer(project_id: str, op: str, arg: str, args: dict | None = None, question: str = "") -> dict:
    """The composite for a lookup, then the relevance gate (``relevance``): a result that does not contain the
    question's subject is marked off_subject and never stands as the answer; an off-subject, partial or empty result
    carries one bounded full-text search over every indexed text of the project (``text_search``)."""
    res = _answer(project_id, op, arg, args)
    if not isinstance(res, dict):
        return res
    try:
        return gated(project_id, res.get("_op") or op, arg, args, res, question)
    except Exception:   # noqa: BLE001 - the gate never fails the turn: the composite stands as the model's input
        log.warning("agent v2: relevance gate failed for %s(%r) on %s", op, arg, project_id, exc_info=True)
        return res


def _answer(project_id: str, op: str, arg: str, args: dict | None = None) -> dict:
    from project_record import answers
    args = dict(args or {})
    if op == "text_search":
        return text_facts(project_id, arg, args)
    if op == "project_status":
        import main
        try:
            readiness = main.project_readiness(project_id)
        except Exception:   # noqa: BLE001 - the record's half still answers; the reply says readiness did not run
            readiness = None
        return answers.project_status(project_id, readiness)
    if op == "room_facts":
        res = answers.room_facts(project_id, arg, topic=args.get("topic", ""))
    elif op == "schedule_facts":
        res = answers.schedule_facts(project_id, arg, want=args.get("want", ""))
    elif op == "count_facts":
        rooms = arg if _room_named(arg, vocab(project_id)) else ""
        res = answers.count_facts(project_id, arg, marks=args.get("marks") or (), rooms=rooms,
                                  sheets=args.get("sheets") or ())
        if args.get("sheet_label"):
            res["offer_sheet"] = args["sheet_label"]
    elif op == "project_facts":
        res = answers.project_facts(project_id, args.get("topic", ""), arg)
    elif op == "spec_facts":
        res = answers.spec_facts(project_id, arg)
    elif op == "note_facts":
        from project_record import notes
        res = notes.note_facts(project_id, arg)
    elif op == "sheet_facts":
        res = answers.sheet_facts(project_id, arg)
    elif op in ("assembly_facts", "product_facts"):
        from project_record import printed
        res = getattr(printed, op)(project_id, arg)
    elif op == "item_facts":
        res = answers.item_facts(project_id, arg, item=args.get("item", ""), room=args.get("room", ""))
    elif op == "finish_rooms":
        res = answers.finish_rooms(project_id, arg, family=args.get("family", ""))
    elif op == "quantity_facts":
        res = quantity_facts(project_id, arg, args.get("scope", ""), args.get("unit", ""))
    else:
        res = (answers.lookup_mark(project_id, arg, family=args.get("family", "")) if op == "lookup_mark"
               else getattr(answers, op)(project_id, arg))
    if args.get("compound") and isinstance(res, dict):
        res["compound_question"] = True
    if args.get("graphics") and isinstance(res, dict) and not (op == "assembly_facts" and res.get("status") == "ok"):
        # a section / detail the record prints is recited in code; one it does not hold goes to the model with the
        # graphics limit stated
        res["graphics_question"] = True
    if op == "schedule_facts" and not res.get("schedules") and res.get("status") in ("not_in_record", "partial") \
            and not res.get("item_type") and not res.get("sheets_named") and not res.get("legend_entries"):
        # no schedule is for what was asked: the printed mentions of it (a product, a system), never another schedule
        from project_record import printed
        got = printed.product_facts(project_id, arg)
        if got.get("status") == "ok":
            return {**got, "_op": "product_facts"}
    if op == "schedule_facts" and not res.get("schedules") and res.get("item_type") in (
            "joist", "beam", "column", "shear wall", "footing", "pier"):
        # a structural member no schedule lists (wood framing): the structural general notes' framing facts
        got = answers.project_facts(project_id, "framing", arg)
        if got.get("status") == "ok" and got.get("facts"):
            return {**got, "_op": "project_facts", "schedule_answer": {k: res.get(k) for k in ("say", "item_type") if res.get(k)}}
    if op == "lookup_mark" and res.get("status") == "not_in_record":
        # "what is A206" names a room (or a door) as often as a code: the record answers whichever it holds
        for other in ("room_facts", "door_facts"):
            got = getattr(answers, other)(project_id, arg)
            if got.get("status") != "not_in_record":
                return {**got, "_op": other, **({"graphics_question": True} if args.get("graphics") else {})}
    return res


# ── relevance: the question's subject, the gate on a composite's result, the full-text fallback (2026-10-28) ──────────
# A composite can return something only loosely related to the question (a rebar table for a translucent panel system,
# wind speed for sprinkler design criteria, spec clauses of another section for a plumbing fixture mark). The subject is
# extracted in code; a result that does not contain it is off_subject: never rendered as the answer, never handed to the
# model as covering the question. An off-subject, partial or empty result carries one bounded full-text search over every
# indexed text (agent_v2.textsearch) for the subject, as the passages the model may quote.

_SUBJECT_STOP = frozenset("""
a an the and or nor of for to in on at by with from into onto as is are was were be been being am do does did done has have
had having can could would should will shall may might must what what's whats which who whom whose where when why how
this that these those there here it its it's they them their theirs our ours we us you your yours i me my mine any all
each every some no not none both either neither please tell show shows shown showing give list find describe explain
about regarding re per vs versus than then also just only much many number count total say says said mean means meant
need needs needed require requires required requirement requirements use uses used using go goes going gone get gets
got called call named name names listed indicated indicate indicates provided provide provides specified specify
specifies included include includes contain contains containing see look lookup info information note noted
anything something everything else other another same different between within without over under above below near
like such kind kinds sort sorts style exact exactly specific specifically main overall entire whole new existing
typical typ first second third fourth fifth sixth ground upper lower top bottom level levels floor-to-floor
install installed installing installation mount mounted mounting apply applied happen happens put placed place located
locate location build built construct constructed constructing detail detailed details depict depicts depicted
call calls out callout callouts per there's whats where's which's okay ok thanks know want wanted let lets
one two three four five six seven eight nine ten govern governs governing apply applies applicable
anywhere somewhere everywhere
""".split())
# words that name where or how something is documented, not what it is (the schedule / sheet / plan the answer is on)
_GENERIC_WORDS = frozenset("""
schedule schedules scheduled sheet sheets plan plans drawing drawings page pages section sections spec specs
specification specifications legend legends table tables notes keynote keynotes general project set building job item
items type types requirement criteria data typical design system systems product products work set documents document
manual division part parts article value values info sheet's set's elevation elevations view views diagram diagrams
""".split())
# common construction words: they count toward the subject but alone never make a result about it when the question
# names something more specific
_COMMON_WORDS = frozenset("""
door doors window windows opening openings wall walls floor floors flooring ceiling ceilings room rooms space spaces area
areas panel panels fixture fixtures unit units load loads finish finishes material materials level roof roofs base
paint tile tiles equipment device devices light lights lighting pipe pipes piping duct ducts frame frames glass glazing
office offices restroom restrooms corridor corridors storage mark marks tag tags code codes
""".split())
# a field asked of an item (its height, size, maker) is a distinctive word: a result without that field is partial
# trade abbreviations a schedule prints for the words a question uses (either direction)
_ALIASES = {"carpet": ("CPT", "CPTT"), "luxury": ("LVT", "LVP"), "vinyl": ("LVT", "VCT", "LVP"), "lvt": ("LUXURY VINYL",),
            "vct": ("VINYL COMPOSITION",), "acoustical": ("ACT", "ACP"), "act": ("ACOUSTICAL",), "gypsum": ("GWB", "GYP"),
            "drywall": ("GWB", "GYP", "GYPSUM"), "gwb": ("GYPSUM",), "closet": ("WC",), "toilet": ("WC", "WATER CLOSET"),
            "toilets": ("WC", "WATER CLOSET"), "wc": ("WATER CLOSET",), "lavatory": ("LAV",), "lavatories": ("LAV",),
            "lav": ("LAVATORY",), "urinal": ("UR",), "urinals": ("UR",), "exhaust": ("EF",), "ef": ("EXHAUST",),
            "rooftop": ("RTU",), "voltage": ("VOLTS", "V/PH", "VOLT"), "volts": ("VOLTAGE", "V/PH"), "rtu": ("ROOFTOP",), "frp": ("FIBERGLASS REINFORCED", "FIBERGLASS"),
            "fiberglass": ("FRP",), "rubber": ("RB",), "ceramic": ("CT",), "porcelain": ("PT", "PTF"),
            "quartz": ("QTZ",), "receptacle": ("RECEPT", "REC"), "receptacles": ("RECEPT", "REC"),
            "diffuser": ("SD", "CD"), "sprinkler": ("SPRINKLERED", "SPK"), "demolition": ("DEMO", "REMOVE", "DEMOLISH"),
            "demolish": ("DEMO", "REMOVE", "DEMOLITION"), "demo": ("DEMOLITION", "DEMOLISH", "REMOVE"),
            "remove": ("DEMO", "DEMOLISH", "REMOVAL"), "removed": ("DEMO", "DEMOLISH", "REMOVE"), "rebar": ("REINFORCING", "REINF", "A615"),
            "occupant": ("OCC", "OCCUPANCY LOAD"), "fire": ("FIRE-RATED", "RATED")}
_DISCIPLINE_WORDS = (("plumbing", re.compile(r"\bplumb(?:ing|er|ers)\b", re.I)),
                     ("electrical", re.compile(r"\belectric(?:al|ian)?\b", re.I)),
                     ("mechanical", re.compile(r"\bmechanical\b|\bhvac\b", re.I)),
                     ("fire_protection", re.compile(r"\bfire\s+protection\b|\bfire\s+sprinklers?\b", re.I)),
                     ("structural", re.compile(r"\bstructural\b", re.I)),
                     ("civil", re.compile(r"\bcivil\b", re.I)),
                     ("landscape", re.compile(r"\blandscap\w*\b", re.I)))
_DISCIPLINE_TERMS = {"plumbing", "plumber", "plumbers", "electrical", "electric", "electrician", "mechanical", "hvac",
                     "structural", "civil", "landscape", "landscaping", "architectural", "protection"}
_FAMILY_DISCIPLINE = {"electrical": "electrical", "plumbing": "plumbing", "hvac_air": "mechanical", "mechanical": "mechanical",
                      "fire": "fire_protection"}
_SHEET_PREFIX = (("FP", "fire_protection"), ("FA", "fire_protection"), ("P", "plumbing"), ("E", "electrical"),
                 ("M", "mechanical"), ("H", "mechanical"), ("S", "structural"), ("C", "civil"), ("L", "landscape"),
                 ("A", "architectural"), ("I", "architectural"), ("ID", "architectural"), ("G", "general"),
                 ("T", "general"), ("CS", "general"), ("F", "fire_protection"), ("D", "architectural"),
                 ("ESC", "civil"), ("EC", "civil"))   # erosion & sediment control is civil, not electrical (e2e round 4)
# a designator after the word for what it designates: "panel B", "type C", "keynote 5", "unit 3", "alternate 2"
_DESIGNATOR = re.compile(r"\b((?i:panel(?:board)?|unit|type|set|grid|line|item|mark|tag|keynote|key\s*note|note|"
                         r"alternate|alt))\s*(?i:no\.?\s*|#\s*)?([A-Z]{1,3}\d{0,3}[A-Z]?|\d{1,3}[A-Z]?)\b(?!\s*/)")
_WORD = re.compile(r"[A-Za-z][A-Za-z'’-]*[A-Za-z]|[A-Za-z]{2,}")


def _record_sheets(project_id: str | None) -> tuple[dict, dict]:
    """(canonical sheet number → discipline, sheet_id → discipline) from the record's sheet entities."""
    if not project_id:
        return {}, {}
    from project_record.schema import canonical
    by_no, by_id = {}, {}
    for k, e in (_record_doc(project_id).get("entities") or {}).items():
        if e.get("kind") != "sheet":
            continue
        f = e.get("facts") or {}
        disc = f.get("discipline") or _prefix_discipline(f.get("number"))
        if f.get("number"):
            by_no[canonical(f["number"])] = disc
        by_id[k[6:]] = disc
    return by_no, by_id


def _prefix_discipline(number) -> str:
    m = re.match(r"\s*([A-Z]{1,3})", str(number or "").upper())
    if not m:
        return ""
    lead = m.group(1)
    for prefix, disc in sorted(_SHEET_PREFIX, key=lambda x: -len(x[0])):
        if lead.startswith(prefix) and (len(prefix) > 1 or len(lead) == 1 or lead[:2] not in {p for p, _ in _SHEET_PREFIX}):
            return disc
    return ""


def subject_terms(question: str, intent: dict | None = None, project_id: str | None = None) -> dict:
    """The question's subject, deterministically: marks (codes, tags, designators such as "panel B"), distinctive
    words (item, product and system names, field words such as "voltage"), common construction words, the sheets and
    details it names (places, not the subject), the discipline it names and each word's trade aliases. Stopwords and
    words naming where something is documented (schedule, sheet, plan, spec) are dropped."""
    from project_record.schema import canonical
    c = intent or {}
    text = _clean(" ".join(str(question or c.get("arg") or "").split()))
    sheets, refs = [], []
    for m in _DETAIL_REF.finditer(text):
        sheets.append((m.group(2) or m.group(4)).upper())
        refs.append(f"{m.group(1) or m.group(3)}/{(m.group(2) or m.group(4)).upper()}")
    by_no, _ = _record_sheets(project_id)
    for m in _SHEET_REF.finditer(text):
        tok = m.group(1).upper()
        if canonical(tok) in by_no or re.search(r"\b(?:on|sheet|drawing|page|see)\s+(?:sheet\s+)?" + re.escape(m.group(1)),
                                                text, re.I):
            sheets.append(tok)
    sheet_keys = {canonical(s) for s in sheets}
    unplaced = _DETAIL_REF.sub(" ", text)
    unplaced = _SHEET_REF.sub(lambda m: " " if canonical(m.group(1)) in sheet_keys else m.group(0), unplaced)
    marks = [m for m in _marks_in(unplaced) if canonical(m) not in sheet_keys and m.lower() not in _SUBJECT_STOP]
    forms = {}
    for m in _DESIGNATOR.finditer(unplaced):
        tok = m.group(2).upper()
        if tok in marks or canonical(tok) in sheet_keys or tok.lower() in _SUBJECT_STOP:
            continue
        marks.append(tok)
        if not (re.search(r"[A-Z]", tok) and re.search(r"\d", tok)):
            # a bare letter or number is searched with the word that designates it ("PANEL B", "KEYNOTE 5")
            word = re.sub(r"\s+", r"\\s*", re.escape(m.group(1).upper()))
            forms[tok] = (r"(?<![A-Z0-9])" + word + r"\s*(?:NO\.?\s*|#\s*)?['\"]?" + re.escape(tok) + r"['\"]?(?![A-Z0-9])")
    arg = str(c.get("arg") or "")
    if c.get("op") in ("door_facts", "room_facts", "lookup_mark") and arg and len(arg) <= 12 and " " not in arg \
            and re.search(r"\d", arg) and arg.upper() not in marks and canonical(arg) not in sheet_keys:
        marks.append(arg.upper())
    mark_keys = {canonical(m) for m in marks}
    words, common, seq = [], [], []
    plain = _DETAIL_REF.sub(" ", text)
    plain = _CODE_TOKEN.sub(lambda m: " " if any(ch.isdigit() for ch in m.group(1)) else m.group(0), plain)
    plain = _DESIGNATOR.sub(lambda m: m.group(0)[:m.start(2) - m.start(0)], plain)
    plain = _SHEET_REF.sub(" ", plain)
    body = re.sub(r"\b\d+[\w/.-]*", lambda m: " " * len(m.group(0)), plain)
    # a construction concept the question names ("freeze protection", "backflow", "cleanouts"): one term whose printed
    # spellings (HEAT TRACE / HEAT TAPE…, RPZ / DCVA…, CO / FCO…) are OR alternatives for its words only
    from project_record import concepts as _concepts
    found = _concepts.find(body)
    concept_terms, at_concept = [], {}
    for x in found:
        at_concept[x["span"][0]] = x
    spans = [x["span"] for x in found]
    placed = set()
    for wm in _WORD.finditer(body):
        start = wm.start()
        span = next((s for s in spans if s[0] <= start < s[1]), None)
        if span is not None:
            if span in placed:
                continue
            placed.add(span)
            x = at_concept[span[0]]
            term = x["said"]
            if canonical(term) in mark_keys:
                continue
            seq.append(term)
            if term not in words:
                words.append(term)
            concept_terms.append({"term": term, "concept": x["concept"], "printed": x["printed"]})
            continue
        w = wm.group(0)
        low = w.lower().strip("'’-").replace("’", "'")
        low = re.sub(r"'s$", "", low)
        if len(low) < 3 or low in _SUBJECT_STOP or low in _GENERIC_WORDS or low in _DISCIPLINE_TERMS:
            continue
        if canonical(low) in mark_keys or canonical(low) in sheet_keys:
            continue
        seq.append(low)
        bucket = common if low in _COMMON_WORDS else words
        if low not in bucket:
            bucket.append(low)
    disciplines = [d for d, rx in _DISCIPLINE_WORDS if rx.search(text)]
    fam = (c.get("args") or {}).get("family")
    if not disciplines and _FAMILY_DISCIPLINE.get(fam or ""):
        disciplines = [_FAMILY_DISCIPLINE[fam]]
    aliases = {w: _ALIASES[w] for w in words + common if w in _ALIASES}
    for x in concept_terms:
        aliases[x["term"]] = tuple(dict.fromkeys([*aliases.get(x["term"], ()), *x["printed"]]))
    return {"text": text, "marks": marks, "words": words, "common": common, "sequence": seq, "sheets": sheets,
            "refs": refs, "disciplines": disciplines, "aliases": aliases, "mark_forms": forms,
            **({"concepts": concept_terms} if concept_terms else {})}


def _empty_subject(s: dict) -> bool:
    return not (s.get("marks") or s.get("words") or s.get("common"))


# keys of a composite's result that echo the question or describe the search; never evidence that it holds the subject
_ECHO_KEYS = {"query", "q", "say", "missing", "searched", "looked_in", "suggestions", "next_read", "relevant_pages", "why",
              "asked_name", "want", "topic", "topics", "matched_by", "resolved_by", "levels_asked", "facts_composite",
              "do_not_guess", "composite", "record_state", "record_built_at", "compound_question", "graphics_question",
              "status", "coverage", "_op", "text_search", "relevance", "off_subject", "off_subject_result", "sheets_why",
              "index_note", "ambiguous", "candidates_note", "offer_sheet", "dropped_by_units", "words", "terms",
              "query_words", "asked", "searched_words"}
# a dict's keys name its fields ("height", "voltage" as a schedule column): evidence of the field asked, except the
# containers every composite has
_CONTAINER_KEYS = {"text", "label", "kind", "id", "source", "sources", "cells", "row", "rows", "value", "values", "items",
                   "matches", "results", "entity", "links", "role", "column", "columns", "sheet", "sheet_id", "sheets",
                   "bbox", "bbox_norm", "page", "region", "crop", "n", "key", "keys", "count", "how", "method", "via"}


# a source file or an entity id ("liberty-concession.pdf#19", "detail:x.pdf#19:1"): never evidence of the subject
_ID_VALUE = re.compile(r"^(?:[\w.-]+\.pdf(?:#\d+)?|[a-z_]+:[\w.#:@~-]+|[0-9a-f]{12,})$", re.I)


def _payload_text(res, parent: str = "", depth: int = 0, out=None) -> list[str]:
    out = [] if out is None else out
    if depth > 8 or len(out) > 6000:
        return out
    if isinstance(res, dict):
        for k, v in res.items():
            if k in _ECHO_KEYS or k == "printed_in_room_note":
                continue
            if k == "printed_in_room" and isinstance(v, list):
                # the labels a plan prints in the room count as the room's content (BATTING CAGES in the turf room);
                # their placement method and the key name are not evidence of the subject
                out.extend(str(x.get("text") or "") for x in v if isinstance(x, dict) and x.get("text"))
                continue
            if k not in _CONTAINER_KEYS and not str(k).startswith("_"):
                out.append(str(k).replace("_", " "))
            _payload_text(v, k, depth + 1, out)
    elif isinstance(res, (list, tuple)):
        for v in res:
            _payload_text(v, parent, depth + 1, out)
    elif isinstance(res, str):
        if res.strip() and not _ID_VALUE.match(res.strip()):
            out.append(res)
    elif isinstance(res, (int, float)) and not isinstance(res, bool):
        out.append(str(res))
    return out


_SPEC_NO = re.compile(r"(?<!\d)(\d{2})\s?(\d{2})\s?(\d{2})(?!\d)")


def _spec_discipline(number: str) -> str:
    m = _SPEC_NO.search(str(number or ""))
    if not m:
        return ""
    div = int(m.group(1))
    return {21: "fire_protection", 22: "plumbing", 23: "mechanical", 25: "mechanical", 26: "electrical", 27: "electrical",
            28: "electrical", 3: "structural", 4: "structural", 5: "structural", 31: "civil", 32: "civil",
            33: "civil", 0: "general", 1: "general"}.get(div, "architectural")


def _result_disciplines(project_id: str | None, res: dict) -> set:
    """The disciplines the result's evidence comes from: its sheets (record sheet identity, else the number's prefix),
    the code families it names and its specification sections' divisions."""
    from project_record.schema import canonical
    by_no, by_id = _record_sheets(project_id)
    found: set = set()

    def walk(x, parent="", depth=0):
        if depth > 8:
            return
        if isinstance(x, dict):
            for k, v in x.items():
                if k in _ECHO_KEYS:
                    continue
                if k in ("sheet", "sheet_no", "schedule_sheet", "sheet_number") and isinstance(v, str) and v:
                    found.add(by_no.get(canonical(v)) or by_id.get(v) or _prefix_discipline(v))
                elif k == "sheet_id" and isinstance(v, str) and v in by_id:
                    found.add(by_id[v])
                elif k in ("sheets", "drawn_on_sheets") and isinstance(v, list):
                    for s in v:
                        if isinstance(s, str):
                            found.add(by_no.get(canonical(s)) or _prefix_discipline(s))
                elif k == "family" and isinstance(v, str) and _FAMILY_DISCIPLINE.get(v):
                    found.add(_FAMILY_DISCIPLINE[v])
                elif k in ("section", "number") and parent in ("sections", "specification", "spec_clauses",
                                                                "spec_clauses_naming_it", "clauses") and isinstance(v, str):
                    found.add(_spec_discipline(v))
                else:
                    walk(v, k, depth + 1)
        elif isinstance(x, list):
            for v in x:
                walk(v, parent, depth + 1)
    walk(res)
    found.discard("")
    found.discard(None)
    return found


def _matches(subject: dict, text: str) -> dict:
    from agent_v2 import textsearch
    # a designator is matched alone here ("5" in a keynote result whose number field is "5"); the full-text search
    # needs its word too (mark_forms)
    terms = textsearch.compile_terms({**subject, "mark_forms": {}})
    hit = {t for _k, t in textsearch._hits(text, terms)}
    return {"marks": [m for m in subject["marks"] if m in hit], "words": [w for w in subject["words"] if w in hit],
            "common": [w for w in subject["common"] if w in hit]}


def _spec_scope_off(project_id: str | None, subject: dict, res: dict) -> str:
    """A specification answer from another section's scope: the record holds sections whose own title names the
    subject, and none of them is among the sections returned. Returns why, or ""."""
    from agent_v2 import textsearch
    from project_record.schema import canonical
    returned = {canonical(s.get("number") or s.get("section")) for s in res.get("sections") or [] if isinstance(s, dict)}
    returned.discard("")
    if not returned or not project_id:
        return ""
    if _SPEC_NO.search(subject.get("text") or ""):
        return ""            # the question names its section by number: the composite resolved it
    names = subject["words"] or subject["common"]
    if not names:
        return ""
    sub = {"marks": [], "words": names, "common": [], "aliases": subject.get("aliases") or {}}
    terms = textsearch.compile_terms(sub)
    own = {}
    for e in (_record_doc(project_id).get("entities") or {}).values():
        if e.get("kind") != "spec":
            continue
        title = str((e.get("facts") or {}).get("title") or "")
        hit = {t for _k, t in textsearch._hits(title, terms)}
        if hit and (len(hit) * 2 >= len(names) or any(w in hit for w in subject["words"])):
            own[canonical((e.get("facts") or {}).get("number"))] = f"{(e.get('facts') or {}).get('number')} {title}"
    if own and not returned & set(own):
        return ("the specification sections returned are not the section(s) whose scope names it ("
                + "; ".join(list(own.values())[:3]) + ")")
    return ""


def relevance(project_id: str | None, op: str, res: dict, subject: dict) -> dict:
    """Whether a composite's result contains the question's subject: level on | partial | off, with what matched, what
    is missing and why (see the section doc). A result with no payload (not in the record) is "empty"."""
    out = {"level": "on", "matched": [], "missing": [], "why": ""}
    if _empty_subject(subject) and not subject.get("disciplines"):
        return out
    text = "\n".join(_payload_text(res))
    got = _matches(subject, text)
    out["matched"] = got["marks"] + got["words"] + got["common"]
    miss_marks = [m for m in subject["marks"] if m not in got["marks"]]
    miss_words = [w for w in subject["words"] if w not in got["words"]]
    out["missing"] = miss_marks + miss_words
    if subject["marks"]:
        if not got["marks"]:
            out.update(level="off", why=f"it does not contain {', '.join(subject['marks'])}")
        elif miss_marks or miss_words:
            out.update(level="partial", why=f"it does not contain {', '.join(miss_marks + miss_words)}")
    elif subject["words"]:
        if not got["words"]:
            out.update(level="off", why=f"it does not contain {', '.join(subject['words'])}")
        elif miss_words:
            out.update(level="partial", why=f"it does not contain {', '.join(miss_words)}")
    elif subject["common"] and not got["common"]:
        out.update(level="off", why=f"it does not contain {', '.join(subject['common'])}")
    halves = [h for h in re.split(r"\s+(?:and|plus|&)\s+|\s*,\s*", str(subject.get("text") or ""))
              if len(re.findall(r"[A-Za-z]{3,}", h)) >= 1]
    if out["level"] == "partial" and len(halves) >= 2 and out["missing"]:
        # a missing word brings its own half's other words into the search ("concession ceiling material")
        for h in halves:
            if any(re.search(r"\b" + re.escape(w) + r"\b", h, re.I) for w in out["missing"]):
                out["missing"] = list(dict.fromkeys([*out["missing"], *[w for w in subject["words"] + subject["common"]
                                                                       if re.search(r"\b" + re.escape(w) + r"\b", h, re.I)]]))
    if out["level"] == "on":
        # "ceiling material and attic access": each joined subject needs its own match; a result holding one half is
        # partial, the other half searched (the focus of the full-text fallback)
        if len(halves) >= 2:
            low = text.lower()
            for h in halves:
                hw = [w for w in subject["words"] if re.search(r"\b" + re.escape(w) + r"\b", h, re.I)] or \
                    [w for w in subject["common"] if re.search(r"\b" + re.escape(w) + r"\b", h, re.I)]
                if hw and not any(re.search(r"\b" + re.escape(w[:max(4, len(w) - 2)]), low) for w in hw):
                    every = [w for w in subject["words"] + subject["common"] if re.search(r"\b" + re.escape(w) + r"\b", h, re.I)]
                    out["missing"] = list(dict.fromkeys([*out["missing"], *every]))
                    out.update(level="partial", why=f"it does not contain {', '.join(hw)}")
    asked = set(subject.get("disciplines") or ())
    if asked and out["level"] != "off":
        have = _result_disciplines(project_id, res)
        if have and not (have & asked) and not have <= {"general"}:
            out.update(level="off", why=f"it comes from {', '.join(sorted(have))} sources, not {', '.join(sorted(asked))}")
    if op == "spec_facts" and out["level"] != "off":
        why = _spec_scope_off(project_id, subject, res)
        if why:
            out.update(level="off", why=why)
    return out


def _brief(op: str, res: dict) -> str:
    """What an off-subject result returned, in a line (titles and sheets), never its rows."""
    bits = []
    for key in ("schedules", "matches", "sections", "facts", "tables", "notes", "rooms", "named_sheets", "sheets"):
        for x in (res.get(key) or [])[:4] if isinstance(res.get(key), list) else []:
            if isinstance(x, dict):
                label = " ".join(str(x.get(k)) for k in ("schedule", "mark", "number", "section", "title", "topic",
                                                         "table", "heading", "note", "sheet") if x.get(k))
                if label:
                    bits.append(label[:80])
    for key in ("room", "door"):
        if isinstance(res.get(key), dict):
            bits.append(f"{key} " + str(res[key].get("number") or res[key].get("mark") or ""))
    if not bits:
        bits = [k.replace("_", " ") for k, v in res.items() if v and k not in _ECHO_KEYS and k not in _META_KEYS
                and k not in ("sources", "want", "matched_by")][:6]
    return f"{op}: " + ("; ".join(dict.fromkeys(bits))[:400] or "a result")


RELATED_PASSAGES = 25       # passages handed beside a composite that answers the subject


def gated(project_id: str, op: str, arg: str, args: dict | None, res: dict, question: str = "") -> dict:
    """The composite's result through the relevance gate and, when it is off-subject, partial or empty, the full-text
    fallback (see the section doc). An off-subject result keeps only a one-line brief of what it returned."""
    args = dict(args or {})
    if op in ("project_status", "quantity_facts") or res.get("status") == "failed":
        return res
    if op == "project_facts":
        res = typed_facts(res)
    intent = {"op": op, "arg": arg, "args": args}
    subject = subject_terms(question or arg, intent, project_id)
    if op == "text_search":
        return res
    # the full-text search is for the whole question, whatever composite it was routed to (a room lookup's subject drops
    # the mark a "what is T-12 on the toilet room plans" asks about)
    asked = subject_terms(question or arg, {"op": "text_search", "arg": question or arg, "args": {}}, project_id)
    st = res.get("status")
    if st == "not_taken_off":
        return res              # nothing measured is a statement, not an answer to gate; the takeoff is offered
    rel = relevance(project_id, op, res, subject) if st in ("ok", "partial") and not found_nothing(res) else \
        {"level": "empty", "matched": [], "missing": subject["marks"] + subject["words"], "why": "it returned nothing"}
    rel["subject"] = {k: subject[k] for k in ("marks", "words", "common", "sheets", "disciplines") if subject.get(k)}
    if rel["level"] == "on" and st == "ok" and not (args.get("graphics") and subject.get("refs")):
        res["relevance"] = rel
        # the composite answers the subject; what else the set prints about it (the next note of a block, a civil
        # note beside a schedule, a spec clause) is handed beside it, never in place of it (indexer -> handoff audit:
        # 93% of the key facts the handoff missed were printed in the index)
        if not _empty_subject(subject):
            try:
                from agent_v2 import retrieval
                ts = retrieval.search(project_id, asked, limit=RELATED_PASSAGES, reword=True)
                # a passage the hand-off already shows (the composite as handed is cut at _compact's limit) is not
                # repeated; one only the uncut result holds is still handed
                held = re.sub(r"[^A-Z0-9]", "", _compact(res).upper())
                ts["passages"] = [x for x in ts.get("passages") or []
                                  if re.sub(r"[^A-Z0-9]", "", str(x.get("text") or "").upper())[:120] not in held]
                if ts["passages"]:
                    res["text_search"] = {**ts, "related": True}
            except Exception:   # noqa: BLE001 - the composite stands without it
                log.warning("agent v2: related full-text search failed for %s", project_id, exc_info=True)
        return res
    out = res
    if rel["level"] == "off":
        keep = {k: res[k] for k in ("query", "looked_in", "searched", "sources", "record_state", "record_built_at",
                                    "compound_question", "graphics_question", "_op") if k in res}
        keep["sources"] = []
        out = {**keep, "status": "partial", "off_subject": True,
               "off_subject_result": {"op": op, "status": st, "returned": _brief(op, res), "why": rel["why"]},
               "missing": [f"the {op} result is off the question's subject ({rel['why']}): it is not the answer"]}
    elif rel["level"] == "partial":
        out = {**res, "status": "partial",
               "missing": list(res.get("missing") or []) + [f"the {op} result covers only part of it: {rel['why']}"]}
    out["relevance"] = rel
    if _empty_subject(subject) and not subject.get("refs"):
        return out
    try:
        from agent_v2 import retrieval
        # a partial result: the search is for what it missed ("dishwasher"), the words it matched ("break room") only
        # rank; an off-subject or empty one looks for the whole subject
        focus = [m for m in rel.get("missing") or [] if m] if rel["level"] == "partial" else []
        out["text_search"] = retrieval.search(project_id, {**asked, **({"focus": focus} if focus else {})}, reword=True)
    except Exception as error:   # noqa: BLE001 - said, never silently empty
        log.warning("agent v2: full-text fallback failed for %s", project_id, exc_info=True)
        out["text_search"] = {"error": f"{type(error).__name__}: {str(error)[:200]}", "passages": [], "count": 0,
                              "terms": subject["marks"] + subject["words"] + subject["common"]}
    return out


# ── routed: demolition / existing conditions, read from the full text ──
DEMO = re.compile(r"\bdemo(?:lition|lish\w*)?\b|\bremov(?:e|ed|al|ing)\b|\bexisting\s+to\s+remain\b|\bto\s+remain\b|"
                  r"\b(?:to\s+be|being|be|is|are)\s+(?:removed|demolished|salvaged|relocated|abandoned)\b|\bsalvag\w+|"
                  r"\babandon(?:ed)?\s+in\s+place\b|\bexisting\s+(?:conditions?|construction|finish\w*|floor\w*|ceilings?|"
                  r"walls?|doors?|fixtures?|equipment|carpet|tile|roof\w*|partitions?|framing)\b", re.I)


def _demolition_record(project_id: str, query: str, args: dict) -> dict:
    """The record's demolition notes for a demolition question: the room's demolition topic when a room is named
    (room_facts), else every printed demolition note and keynote naming the subject (product_facts). Never fails."""
    try:
        if args.get("room"):
            from project_record import answers
            got = answers.room_facts(project_id, args["room"], topic="demolition")
        else:
            from project_record import printed
            got = printed.product_facts(project_id, query)
    except Exception:   # noqa: BLE001 - the full-text passages still stand
        log.warning("agent v2: demolition record lookup failed on %s", project_id, exc_info=True)
        return {}
    if not isinstance(got, dict) or got.get("status") in ("not_in_record", "error", None):
        return {}
    return {"record_demolition": got}


def text_facts(project_id: str, query: str, args: dict | None = None) -> dict:
    """A question the record holds no composite for (demolition / existing conditions): the full-text search for its
    subject over every indexed text (a demolition question searches "demolition" and "remove" too). Partial with the passages (the model
    quotes them), or not_in_record with what was searched."""
    from agent_v2 import retrieval
    args = dict(args or {})
    subject = subject_terms(query, {"op": "text_search", "arg": query, "args": args}, project_id)
    topic = args.get("topic") or ""
    if topic == "demolition":
        for w in ("demolition", "remove"):
            if w not in subject["words"] and not any(w[:4] in x for x in subject["words"]):
                subject["common"].append(w)
                subject["aliases"][w] = _ALIASES.get(w, ())
    ts = retrieval.search(project_id, subject, reword=True)
    recorded = _demolition_record(project_id, query, args) if topic == "demolition" else {}
    out = {"query": query, "topic": topic, "text_search": ts, **recorded,
           "looked_in": ts.get("searched") or ["the project's indexed text"], "sources": [
               {"sheet_id": p.get("sheet_id"), "sheet": p.get("sheet"), "bbox_norm": p.get("bbox_norm"), "text": p.get("text")}
               for p in ts.get("passages") or [] if p.get("sheet_id")][:8]}
    if recorded.get("record_demolition"):
        out["status"] = "partial"
        out["missing"] = ["the record's demolition notes are listed with their rooms and sheets; the passages add what "
                          "else prints it; quote only these"]
    elif ts.get("passages"):
        out["status"] = "partial"
        out["missing"] = ["no record composite answers this: the passages that print it are listed; quote only them"]
    else:
        out.update(status="not_in_record", say=f"No indexed text prints {' / '.join(ts.get('terms') or [query])[:200]}"
                   + (f" ({retrieval.expansion_line(ts['expanded'])[:400]})" if ts.get("expanded") else "") + ".",
                   searched=ts.get("searched") or [])
    if ts.get("still_indexing") == "indexing":
        # the sheets are read, the search index is not in yet: said, never "not in the set"
        out["missing"] = [*(out.get("missing") or []), "still indexing for search: the plan set's text is not all searchable "
                          "yet (a minute or so); say so, and offer to look again or to read a named sheet"]
        if out.get("status") == "not_in_record":
            out["say"] = (f"Still indexing for search: nothing searchable yet prints "
                          f"{' / '.join(ts.get('terms') or [query])[:200]}. The sheets are read; search finishes in a minute or so.")
    return out


# ── code-summary facts typed by unit ──
_FACT_UNITS = {"occupant_load": {"", "occupants", "occ", "persons", "people", "person", "ppl"},
               "building_area": {"", "sf", "gsf", "nsf", "acres"}, "scope_area": {"", "sf", "gsf", "nsf"},
               "allowable_area": {"", "sf"}, "area": {"", "sf", "acres"}, "site_area": {"", "sf", "acres"},
               "live_load": {"", "psf", "ksf", "lbs", "lb"}, "dead_load": {"", "psf", "ksf"}, "snow_load": {"", "psf"},
               "wind": {"", "mph", "psf"}, "soil_bearing": {"", "psf", "ksf", "tsf"}, "concrete_strength": {"", "psi", "ksi"},
               "masonry_strength": {"", "psi", "ksi"}, "sprinkler_density": {"", "gpm/sf"}, "hose_allowance": {"", "gpm"},
               "stories": {""}, "building_height": {"", "ft", "feet", "'", "in", '"'}, "panel_load": {"", "kva", "va", "a", "kw"}}


def typed_facts(res: dict) -> dict:
    """project_facts with each typed value checked against the quantity it is filed under: a value whose unit does not
    fit (inches or SF as an occupant load, a length as a wind speed) is dropped and listed, never recited."""
    facts = res.get("facts")
    if not isinstance(facts, list):
        return res
    keep, dropped = [], []
    for f in facts:
        if not isinstance(f, dict):
            keep.append(f)
            continue
        allowed = _FACT_UNITS.get(str(f.get("topic") or ""))
        unit = str(f.get("unit") or "").strip().lower()
        value = str(f.get("value") or "")
        bad = allowed is not None and unit not in allowed
        if allowed is not None and not unit and f.get("topic") in ("occupant_load", "stories") and \
                re.search(r"\d\s*(?:\"|''|'|in\b|inch|ft\b|sf\b|psf\b)", value, re.I):
            bad = True          # the unit printed inside the value (36", 12 SF)
        if bad:
            dropped.append({k: f.get(k) for k in ("topic", "value", "unit", "sheet_no")})
        else:
            keep.append(f)
    if not dropped:
        return res
    out = {**res, "facts": keep, "dropped_by_units": dropped}
    if not keep and out.get("status") == "ok":
        out["status"] = "partial"
        out["missing"] = list(out.get("missing") or []) + ["every value found had a unit that does not fit the asked quantity"]
    return out


# ── code-rendered replies ───────────────────────────────────────────────────────────────────────────────────────────

FOOTER = "\n\n_From the project record; the sources are linked below._"


def _row_extras(r: dict) -> list[str]:
    """A row's keyed notes with their text and its cells read with uncertainty ("34" that may be 3/4)."""
    out = [f"  - Note {n['note']}: {n['text']}" for n in r.get("notes_keyed") or []]
    out += [f"  - **Check** {col}: {why}" for col, why in (r.get("uncertain_cells") or {}).items()]
    out += [f"  - **Not readable** {col}: {why}" for col, why in (r.get("unreadable_cells") or {}).items()]
    terms = r.get("abbreviations") or []
    if terms:
        out.append("  - Abbreviations: " + "; ".join(
            f"{t['term']} = {t['expansion']}" + (f" ({t['sheet']} abbreviation list)" if t.get("printed") and t.get("sheet")
                                                 else "" if t.get("printed") else f" ({t.get('note') or 'standard meaning'})")
            + (f"; also printed as {', '.join(t['other_expansions'])}" if t.get("other_expansions") else "")
            for t in terms[:6]))
    return out


def _cells(cells: dict, skip: str = "", limit: int = 60, chars: int = 2400) -> str:
    """A row's printed cells, every column in printed order (a specialty or equipment schedule prints many: an
    accessory's mounting height, finish and model are all the answer); a cut is said, never silent."""
    shown = [(k, v) for k, v in cells.items() if v and v != skip]
    text = " · ".join(f"{k.title()}: {v}" for k, v in shown[:limit])
    if len(text) > chars:
        text = text[:chars].rsplit(" · ", 1)[0]
    kept = text.count(" · ") + 1 if text else 0
    return text + (f" · (+{len(shown) - kept} more columns in the record)" if kept < len(shown) else "")


def _drawn_view_lines(m: dict) -> list[str]:
    """Where a mark's tags are drawn, by titled view (the record's drawn_in_views), and the tags in no titled view."""
    out = []
    if m.get("drawn_in_views"):
        out.append("- Tags drawn in: " + "; ".join(f"{x['view']}" + (f" ({x['sheet']})" if x.get("sheet") and x["sheet"] not in x["view"] else "")
                                                     + (f", {x['tags']} tag{'s' if x.get('tags') != 1 else ''}" if x.get("tags") else "")
                                                     for x in m["drawn_in_views"][:12]))
    for x in (m.get("drawn_not_in_titled_view") or [])[:6]:
        out.append(f"- {x.get('tags')} tag(s) on {x.get('sheet')}: {x.get('say') or 'not inside a titled view'}")
    if m.get("drawn_tags_view_unknown"):
        out.append(f"- {m['drawn_tags_view_unknown']} more tag(s) are counted whose view the record does not locate")
    return out


def view_say(res, depth: int = 0) -> list[str]:
    """Every ``say_view`` a composite carries (its own, its schedules', a nested record composite's): which legend
    entries / keynotes are drawn in the view the question names and which are not."""
    out = []
    if depth > 3:
        return out
    if isinstance(res, dict):
        if isinstance(res.get("say_view"), str) and res["say_view"]:
            out.append(res["say_view"])
        for k, val in res.items():
            if k != "say_view" and isinstance(val, (dict, list)):
                out += view_say(val, depth + 1)
    elif isinstance(res, list):
        for x in res[:12]:
            out += view_say(x, depth + 1)
    return list(dict.fromkeys(out))


def _sheet_list(sheets) -> str:
    sheets = [s for s in sheets or [] if s]
    return ", ".join(sheets[:12]) + (f" and {len(sheets) - 12} more" if len(sheets) > 12 else "")


def _review_lines(res: dict) -> list[str]:
    """The open conflicts and one-letter twins the answer's entities carry: always printed, never dropped."""
    lines = []
    seen = set()
    for c in res.get("conflicts") or []:
        vals = " vs ".join(f"\"{str(x.get('value'))[:60]}\" ({(x.get('source') or {}).get('sheet') or '?'})"
                           for x in c.get("values") or [])
        key = (c.get("about"), c.get("field"))
        if key not in seen:
            seen.add(key)
            lines.append(f"- **Conflict** ({c.get('about') or 'this'} {c.get('field')}): {vals}")
    for t in res.get("near_keys") or []:
        key = (t.get("of"), t.get("code"))
        if key in seen:
            continue
        seen.add(key)
        where = "; ".join(t.get("defined_by") or []) or (f"drawn on {_sheet_list(t.get('drawn_on'))}" if t.get("drawn_on") else "")
        lines.append(f"- **Check:** {t.get('of') or 'this code'} and {t['code']} are one letter apart ({t['how']})"
                     + (f"; {t['code']}: {where}" if where else "") + ". Possibly a typo; not merged.")
    for m in res.get("mark_mismatches") or []:
        # the same item marked differently by two disciplines' schedules (architectural WC-3 / plumbing WC-2)
        if ("mark", m.get("why")) not in seen:
            seen.add(("mark", m.get("why")))
            lines.append(f"- **Mark mismatch:** {m['why']}")
    return lines


def _with_review(body: str, res: dict) -> str:
    extra = _review_lines(res)
    return body + ("\n\n**Review items**\n" + "\n".join(extra[:10]) if extra else "")


def render(op: str, res: dict) -> str:
    st = res.get("status")
    if op == "spec_facts" and res.get("division_answer"):
        return _spec(res)       # "is there a Division 07 section": yes / no first, then what the package includes
    if st == "not_in_record" and op == "spec_facts" and res.get("drawing_products_matching"):
        # no section, but the drawings name the product: those, never "not in the record" alone
        return _spec(res)
    if st == "not_in_record":
        return (f"{res.get('say') or 'That is not in the project record.'} I looked in "
                f"{'; '.join(res.get('searched') or [])}."
                + (f" Closest: {', '.join(list(dict.fromkeys(res['suggestions']))[:5])}." if res.get("suggestions") else "")
                + (" Nothing is guessed from the sheets." if not res.get("relevant_pages") else
                   f" The record points at {', '.join(p['sheet'] for p in res['relevant_pages'])} for it.")
                + " I can search the drawings for it if you want.")
    fn = {"lookup_mark": _mark, "room_facts": _room, "door_facts": _door, "project_status": _status,
          "schedule_facts": _schedule, "count_facts": _count, "sheet_facts": _sheets,
          "project_facts": _facts, "spec_facts": _spec, "quantity_facts": _quantities, "note_facts": _notes,
          "assembly_facts": _assembly, "product_facts": _product, "item_facts": _item,
          "finish_rooms": _finish_rooms}[op]
    text = fn(res)
    looked = [str(x).split(" (")[0] for x in res.get("looked_in") or []][:4]
    if looked and text.endswith(FOOTER):
        # what was searched, always: an answer never reads as more complete than the record's coverage
        text = text[:-len(FOOTER)] + f"\n\n_From the project record (looked in: {'; '.join(looked)}); the sources are linked below._"
    return text


_FIELD_LINES = ("manufacturer", "model", "description", "electrical", "capacity", "location", "mounting", "size")


def _where(r: dict) -> str:
    return f"{r.get('schedule') or 'schedule'}, {r.get('sheet') or '?'}" + (f", {r['discipline']}" if r.get("discipline") else "")


def union_lines(u: dict, mark: str = "") -> list[str]:
    """The rows of one mark on every schedule (answers.mark_union): the same item on other disciplines' schedules, the
    rows that name it, the panel circuits it is served from, the marks its rows name, and which row supplies which
    field. Nothing a schedule prints is left for the model to find."""
    lines = []
    for r in u.get("_others") or []:
        lines.append(f"- Also {r.get('mark') or mark} on the {_where(r)}: {_cells(r['cells'], skip=r['row'])}")
        lines += _row_extras(r)
    for r in sorted((u.get("named_in") or [])[:6], key=lambda r: not r.get("keyed")):
        if r.get("keyed"):
            lines.append(f"- Also listed on the {_where(r)} (row {r.get('row') or '?'}): {_cells(r['cells'], skip=r['row'])}")
        else:
            lines.append(f"- Named in the {_where(r)}, row {r.get('row') or '?'}: \"{(r.get('printed_as') or '')[:160]}\"")
    for r in (u.get("served_by") or [])[:4]:
        lines.append(f"- Served from {r.get('panel') or r.get('schedule') or 'a panel'} ({r.get('sheet') or '?'}), the row of "
                     f"circuit {r.get('row') or '?'} printing \"{(r.get('printed_as') or '')[:120]}\": "
                     f"{_cells(r['cells'], skip=r['row'], limit=12)}")
    for lk in (u.get("linked") or [])[:6]:
        if lk.get("mark"):
            rows = lk.get("rows") or []
            lines.append(f"- Its row names {lk['mark']} (\"{lk.get('via', '')[:80]}\"): "
                         + ("; ".join(f"{r['schedule']} ({r['sheet']}): {_cells(r['cells'], skip=r['row'], limit=10)}"
                                      for r in rows[:2]) if rows else "no schedule row defines it"))
        elif lk.get("schedule"):
            lines.append(f"- Fed from {lk['schedule']} ({lk.get('sheet') or '?'}): \"{lk.get('via', '')[:80]}\"")
    fields = u.get("fields") or {}
    shown = [(role, fields[role]) for role in _FIELD_LINES if fields.get(role)]
    if shown and len({x.get("schedule") for _, xs in shown for x in xs}) > 1:
        lines.append("- Which schedule prints what: " + "; ".join(
            f"{role}: " + ", ".join(f"{x['value']} ({x.get('schedule')}, {x.get('sheet')})" for x in xs[:2])
            for role, xs in shown[:6]))
    for r in (u.get("possible_rows") or [])[:2]:
        lines.append(f"- **Check:** {r['why']} — {_cells(r['cells'], skip=r['row'], limit=10)}")
    if u.get("not_printed") and not u.get("possible_rows"):
        lines.append(f"- Not printed: {u['not_printed']['say']}")
    return lines


def _mark(res: dict) -> str:
    out = []
    review = {"conflicts": [], "near_keys": []}
    if not res.get("matches") and res.get("named_in_rows"):
        lines = [res.get("say") or f"No schedule row is keyed {res.get('query')}."]
        for r in res["named_in_rows"][:8]:
            lines.append(f"- {_where(r)}, row {r.get('row') or '?'}: \"{(r.get('printed_as') or '')[:120]}\" — "
                         f"{_cells(r['cells'], skip=r['row'], limit=12)}")
        return "\n".join(lines) + FOOTER
    for m in res["matches"]:
        head = f"**{m['mark']}**" + (f" ({m['family'].replace('_', ' ')})" if m.get("family") else "")
        lines = [head]
        for r in m["schedule_rows"][:3]:
            lines.append(f"- {r['schedule']} ({r['sheet']}): {_cells(r['cells'], skip=r['row'])}")
            lines += _row_extras(r)
        for r in (m.get("named_in_rows") or [])[:4]:
            lines.append(f"- {'Listed on' if r.get('keyed') else 'Named in'} the {_where(r)}, row {r.get('row') or '?'}: "
                         f"\"{(r.get('printed_as') or '')[:120]}\" — {_cells(r['cells'], skip=r['row'], limit=12)}")
        u = m.get("all_schedules") or {}
        if u:
            lines += union_lines({**u, "_others": m.get("same_item_rows") or []}, m["mark"])
        if m.get("kind") == "hardware_set":
            doors = m.get("openings") or []
            lines.append(f"- Doors with this set ({len(doors)}): " + (", ".join(d["door"] for d in doors) if doors else
                                                                       "no door schedule row names this set"))
            for it in (m.get("set_items") or [])[:24]:
                maker = it.get("manufacturer") or "; ".join(
                    f"{x['maker']}" + (" (basis of design)" if x.get("role") == "basis_of_design" else "")
                    + f" per {x['section']}" for x in (it.get("specified") or [])[:2])
                lines.append("  - " + " ".join(str(it[k]) for k in ("qty", "item", "model", "finish") if it.get(k))
                             + (f" — {maker}" if maker else " — no maker printed"))
            for kind, makers in list((m.get("section_products") or {}).items())[:16]:
                lines.append(f"  - {kind} per the hardware section: " + "; ".join(
                    x["maker"] + (" (basis of design)" if x.get("role") == "basis_of_design" else "") for x in makers[:3]))
            if m.get("spec_text"):
                lines.append(f"- Hardware section text for the set: \"{m['spec_text'][:500]}\"")
        for r in (m.get("probable_equivalent_rows") or [])[:3]:
            lines.append(f"- Probable equivalent {r.get('mark')} on the {_where(r)} (the same item by its description; marked "
                         f"differently, not confirmed): {_cells(r['cells'], skip=r.get('row') or '')}")
            lines += _row_extras(r)
        for g in (m.get("schedule_notes") or [])[:2]:
            lines.append(f"- Notes printed under the {g['schedule']} ({g.get('sheet') or '?'}; the row names no note number): "
                         + " ".join(f"{n}. {t}" for n, t in g["notes"].items())[:1500])
        for vr in m.get("variants") or []:
            lines.append(f"- Variant {vr['row']} ({vr['schedule']}, {vr['sheet']}): {_cells(vr['cells'], skip=vr['row'])}")
        for x in (m.get("named_on_drawings") or [])[:3]:
            # the product's item type by its own words and the schedule or legend it sits in; the heading only as printed
            lines.append(f"- Named on the drawings ({(x.get('source') or {}).get('sheet') or '?'})"
                         + (f" as a {x['item_type']}" if x.get("item_type") else "") + f": {x['text'][:240]}"
                         + (" (basis of design)" if x.get("basis_of_design") else "")
                         + (f" (printed under the heading {x['heading']})" if x.get("heading") else "")
                         + (f"; **unresolved:** the line(s) \"{'; '.join(x.get('unpaired_lines') or [])}\" printed beside it "
                            "could belong to this code or the next block's: confirm on the sheet" if x.get("pairing") == "unresolved" else ""))
        for d in (m.get("details") or [])[:4]:
            lines.append(f"- {'Defined by' if d.get('defines') else 'Named in'} detail {d.get('ref')} {d.get('title') or ''}".rstrip()
                         + (": " + "; ".join(c["text"] for c in d.get("callouts") or [])[:900] if d.get("callouts") else ""))
        for lg in m["legend_entries"][:2]:
            lines.append(f"- {lg['legend'] or 'Legend'} ({lg['sheet']})" + (f": {lg['description'][:200]}" if lg.get("description") else ""))
        for sp in m["specification"][:2]:
            prod = "; ".join(p["text"] + (" (basis of design)" if p.get("role") == "basis_of_design" else "")
                             for p in sp.get("products") or [])[:300]
            lines.append(f"- Specification {sp['section']} {sp.get('title') or ''}".rstrip() + (f": {prod}" if prod else ""))
        for cl in (m.get("spec_clauses_naming_it") or [])[:2]:
            lines.append(f"- Specification {cl.get('section') or ''} names it: \"{cl['text'][:200]}\"")
        if m["rooms"]:
            lines.append("- Rooms: " + ", ".join(r["room"] for r in m["rooms"][:20]))
        if m["drawn_on_sheets"]:
            lines.append(f"- Drawn on {_sheet_list(m['drawn_on_sheets'])}"
                         + (f" ({m['drawn_total']} tags)" if m.get("drawn_total") else ""))
        lines += _drawn_view_lines(m)
        for c in m["conditions"][:3]:
            q = ", ".join(f"{x['value']:,.0f} {x['unit']} {x['status']}" for x in c["quantities"] if isinstance(x.get("value"), (int, float)))
            lines.append(f"- Takeoff condition {c['condition']}" + (f": {q}" if q else ": no quantity yet"))
        for al in m.get("alternates") or []:
            lines.append(f"- Bid {al['alternate'].lower()} ({al.get('sheet') or '?'}): {al['description'][:200]} "
                         "(an option priced separately; the schedule above is the base bid)")
        if m.get("plan_callouts_not_placed_in_a_room"):
            lines.append(f"- {m['plan_callouts_not_placed_in_a_room']} of its plan callouts are not tied to a room "
                         "(the nearest tag was not proven to be the room it sits in)")
        for x in m.get("same_mark_in") or []:
            lines.append(f"- The same mark {x['mark']} is on another discipline's schedule ({(x.get('family') or '').replace('_', ' ')}) "
                         "describing the same item")
        cd = m.get("cross_discipline") or {}
        for disc, block in (cd.get("disciplines") or {}).items():
            lines.append(f"- {disc.title()} schedules mark this item family: "
                         + ", ".join(f"{d['mark']} ({d['sheet']})" for d in block.get("defined") or [])
                         + (f"; drawn on its plans: {', '.join(block['drawn_on_its_plans'])}" if block.get("drawn_on_its_plans") else ""))
        if cd.get("drawn_but_undefined"):
            lines.append(f"- Drawn but defined by no schedule: {', '.join(cd['drawn_but_undefined'])}")
        review.setdefault("mark_mismatches", []).extend(cd.get("mismatches") or [])
        review["conflicts"] += [{**c, "about": m["mark"]} for c in m.get("conflicts") or []]
        review["near_keys"] += [{**t, "of": m["mark"]} for t in m.get("near_keys") or []]
        out.append("\n".join(lines))
    return _with_review("\n\n".join(out), review) + FOOTER


def _item(res: dict) -> str:
    """item_facts: the rows that place the item in the room first (with how), then every row of the item, each mark's
    rows on every schedule, and the room's identity as context."""
    rooms = res.get("rooms") or []
    where = ", ".join(f"{r.get('number')} {r.get('name') or ''}".strip() for r in rooms) or "the room asked"
    lines = [f"**{(res.get('item') or 'Item').capitalize()} in {where}**", res.get("say") or ""]
    for r in res.get("in_room") or []:
        lines.append(f"- In {where}: {_where(r)}, {r.get('mark') or r.get('row') or 'row'} ({r['how']}): "
                     f"{_cells(r['cells'], skip=r.get('row') or '')}")
        lines += _row_extras(r)
    others = res.get("rows") or []
    if others:
        lines.append(f"- {'Other' if res.get('in_room') else 'Every'} {res.get('item') or 'item'} row(s) the schedules print:")
        for r in others[:12]:
            lines.append(f"  - {_where(r)}, {r.get('mark') or r.get('row') or 'row'}: {_cells(r['cells'], skip=r.get('row') or '', limit=16)}")
    listed = {r.get("id") for r in (res.get("in_room") or []) + others}
    for it in (res.get("items") or [])[:4]:
        more = union_lines({k: v for k, v in it.items() if k in ("named_in", "served_by", "linked", "fields", "not_printed")}
                           | {"_others": [r for r in it.get("rows") or [] if r.get("id") not in listed]}, it.get("mark") or "")
        if more:
            lines.append(f"- {it.get('mark')} on every schedule:")
            lines += ["  " + x for x in more]
    for n in res.get("notes_tied") or []:
        lines.append(f"- {n['note']} ({n.get('sheet') or '?'}): \"{n['text'][:240]}\"")
    lines += printed_in_room_lines(res)
    return _with_review("\n".join(x for x in lines if x), res) + FOOTER


def printed_in_room_lines(res: dict) -> list[str]:
    """The labels a room's plans print in it, each with its sheet and how it was placed (a nearest-tag placement is
    said to be a lead to check on the plan)."""
    labels = res.get("printed_in_room") or []
    if not labels:
        return []
    out = ["- Printed in the room on its plans (labels; an item not listed may still be drawn there):"]
    for x in labels[:16]:
        how = ("inside the room's outline" if x.get("method") == "room outline" else
               "printed nearest this room's tag; walls not traced, check on the plan")
        out.append(f"  - \"{x['text']}\" ({x.get('sheet') or '?'}; {how})")
    return out


def _finish_lines(r: dict) -> list[str]:
    lines = []
    for fam in ("floor", "base", "wall", "paint", "ceiling", "other"):
        for f in (r.get("finishes") or {}).get(fam) or []:
            line = f"- {fam.title()}: {f['code']}" + (f" ({f['spelling']})" if f.get("spelling") else "") \
                + (f" — {f['what']}" if f.get("what") else "") \
                + ("".join(f" · product: {p['text']}" for p in f.get("products") or []))
            if line not in lines:       # one code linked twice (the schedule row and the plan tag) is one finish
                lines.append(line)
    return lines


def _printed_area(p: dict) -> str:
    """A printed room area with the sheet that prints it, and the other sheets that print it (a different value said)."""
    src = (p.get("source") or {}).get("sheet")
    text = f"printed {p['value']:,.0f} SF" + (f" ({src})" if src else "")
    differ = [f"{x['value']:,.0f} SF on {x['sheet']}" for x in p.get("also_printed_on") or [] if x.get("differs")]
    same = [x["sheet"] for x in p.get("also_printed_on") or [] if not x.get("differs")]
    if same:
        text += f"; also printed on {', '.join(same[:4])}"
    if differ:
        text += f"; **printed differently** as {', '.join(differ[:4])}"
    return text


def _room(res: dict) -> str:
    if res.get("group"):
        head = f"**{res['count']} rooms** ({', '.join(r['room']['number'] + (' ' + r['room']['name'] if r['room'].get('name') else '') for r in res['rooms'][:30])})"
        lines = [head]
        if res.get("one_room_numbered_differently") and res.get("say"):
            lines.append(f"- **Numbered differently:** {res['say']}")
        for s in res.get("finish_sets") or []:
            lines.append(f"- {', '.join(s['rooms'])}: " + (" / ".join(s["finishes"]) if s["finishes"] else "no finish linked"))
        ceil = [(r["room"]["number"], r["ceiling"]) for r in res["rooms"] if r.get("ceiling")]
        for num, c in ceil[:20]:
            lines.append(f"- {num} ceiling: " + " · ".join(x for x in (
                (c.get("finish") or {}).get("value", ""), (c.get("height") or {}).get("value", ""),
                ", ".join(dict.fromkeys(x["code"] + (f" ({x['spelling']})" if x.get("spelling") else "")
                                        + (f" — {x['what']}" if x.get("what") else "") for x in c.get("codes") or []))) if x))
        areas = [(r["room"]["number"], r["area"]) for r in res["rooms"] if (r.get("area") or {}).get("printed") or (r.get("area") or {}).get("measured")]
        for num, a in areas[:30]:
            lines.append(f"- {num} area: " + " · ".join(x for x in (
                _printed_area(a["printed"]) if a.get("printed") else "",
                f"measured {a['measured']['value']:,.0f} SF" if a.get("measured") else "") if x))
        return _with_review("\n".join(lines), res) + FOOTER
    r = res["room"]
    head = f"**Room {r['number']}{(' ' + r['name']) if r.get('name') else ''}**" + (f" (level {r['level']})" if r.get("level") else "")
    lines = [head]
    for x in res.get("numbered_elsewhere") or []:
        # the same room printed with another number elsewhere: both numbers stated with their sheets, never a question
        lines.append(f"- **Numbered differently:** this room is {r['number']} on {_sheet_list(res.get('sheets')) or 'its schedule'}, "
                     f"but {x['number']} on {_sheet_list(x.get('sheets')) or 'its schedule'}"
                     + (f" ({x['schedule']})" if x.get("schedule") else f" ({x['room']})" if x.get("room") else "")
                     + ". Confirm which number the work is priced and placed under.")
    for x in res.get("named_elsewhere") or []:
        lines.append(f"- **Named differently:** the {x['schedule']} ({x['sheet']}) prints {r['number']} as {x['name']}.")
    for fr in res.get("finish_rows") or []:
        cols = [c for c in fr["columns"] if c["role"] not in ("number", "name")]
        if cols:
            lines.append(f"- {fr.get('schedule') or 'Finish schedule'} ({fr.get('sheet')}): "
                         + " · ".join(f"{c['role'].title() if c['role'] != 'other' else c['column'].title()}: {c['value']}"
                                      for c in cols))
        for chk in fr.get("checks") or []:
            lines.append(f"- **Check:** {chk}")
    lines += _finish_lines(res)
    a = res["area"]
    if a.get("printed") or a.get("measured"):
        lines.append("- Area: " + " · ".join(x for x in (
            _printed_area(a["printed"]) if a.get("printed") else "",
            f"measured {a['measured']['value']:,.0f} SF" if a.get("measured") else "") if x))
    ceil = res.get("ceiling") or {}
    for al in res.get("alternates") or []:
        lines.append(f"- Bid {al['alternate'].lower()} ({al.get('sheet') or '?'}): {al['description'][:200]} "
                     + ("(an option priced separately; the finishes above are the base bid)" if _finish_lines(res) else
                        "(an option priced separately; the record links no base-bid finish to this room)"))
    if ceil.get("finish"):
        lines.append(f"- Ceiling: {ceil['finish']['value']}")
    if ceil.get("height"):
        lines.append(f"- Ceiling height: {ceil['height']['value']}")
    if res["doors"]:
        lines.append("- Doors: " + ", ".join(d["door"] for d in res["doors"][:10]))
    for n in res.get("notes") or []:
        lines.append(f"- {n['column'].title()}: {n['text']}")
    for n in res.get("notes_tied") or []:
        lines.append(f"- {'Demolition ' if n.get('demolition') else ''}{n['note']} ({n.get('sheet') or '?'}; {n['how']}): "
                     f"\"{n['text'][:300]}\"")
    lines += printed_in_room_lines(res)
    if res["sheets"]:
        lines.append(f"- Shown on {_sheet_list(res['sheets'])}")
    return _with_review("\n".join(lines), res) + FOOTER


def _finish_rooms(res: dict) -> str:
    codes = ", ".join(f"{c['code']}" + (f" — {c['what']}" if c.get("what") else "")
                      + (f" (printed {', '.join(c['printed_variants'])} on the plans)" if c.get("printed_variants") else "")
                      for c in res.get("codes") or [])
    scope = " ".join([*(f"level {x}" for x in res.get("levels_asked") or []), *(x.lower() for x in res.get("scope_asked") or [])])
    lines = [f"**{len(res.get('rooms') or [])} room(s){(' on ' + scope) if scope else ''}** with {codes or 'that finish'}:"]
    for r in res.get("rooms") or []:
        lines.append(f"- {r['room']}{(' ' + r['name']) if r.get('name') else ''}: {r['code']}"
                     + (f" ({r['spelling']})" if r.get("spelling") else "")
                     + f" — {r['how']} ({r.get('sheet') or '?'}, confidence {r['confidence']:.2f})")
    if res.get("outside_scope"):
        lines.append(f"- Outside the asked scope ({len(res['outside_scope'])}): "
                     + ", ".join(f"{r['room']} ({r['outside']})" for r in res["outside_scope"][:12]))
    if res.get("callouts_unplaced"):
        lines.append(f"- **Check:** {res['callouts_unplaced']} callout(s) of it on the plans are not tied to a room.")
    return _with_review("\n".join(lines), res) + FOOTER


def _door(res: dict) -> str:
    if res.get("group"):
        lines = [f"**{res['count']} doors**"]
        for d in res["doors"]:
            row = d.get("schedule_row")
            lines.append(f"- {d['door']['mark']}: " + (_cells(row["cells"], skip=row["row"], limit=10) if row else "no schedule row"))
        return _with_review("\n".join(lines), res) + FOOTER
    d = res["door"]
    lines = [f"**Door {d['mark']}**" + (f" ({d['opening_kind']} door: {d.get('opening_kind_from')})" if d.get("opening_kind") else "")]
    row = res.get("schedule_row")
    if row:
        lines.append(f"- {row['schedule']} ({row['sheet']}): {_cells(row['cells'], skip=row['row'], limit=40)}")
    for sp in (res.get("specification") or [])[:2]:
        lines.append(f"- Specification {sp['section']} {sp.get('title') or ''}".rstrip())
    for s in res["hardware_sets"]:
        spec = s["specification"][0] if s["specification"] else None
        lines.append(f"- {s['set']}" + (f" — specification {spec['section']} {spec.get('title') or ''}".rstrip() if spec else "")
                     + (f": \"{s['spec_text']}\"" if s.get("spec_text") else ""))
        if s.get("items"):
            for it in s["items"][:20]:
                maker = it.get("manufacturer") or "; ".join(
                    f"{x['maker']}" + (" (basis of design)" if x.get("role") == "basis_of_design" else "")
                    + f" per {x['section']}" for x in (it.get("specified") or [])[:2])
                lines.append("  - " + " ".join(str(it[k]) for k in ("qty", "item", "model", "finish") if it.get(k))
                             + (f" — {maker}" if maker else ""))
        else:
            for hr in s["hardware_schedule"][:12]:
                lines.append(f"  - {hr['schedule']} ({hr['sheet']}): {_cells(hr['cells'], skip=hr['row'])}")
        for kind, makers in list((s.get("section_products") or {}).items())[:12]:
            lines.append(f"  - {kind} per the hardware section: " + "; ".join(
                x["maker"] + (" (basis of design)" if x.get("role") == "basis_of_design" else "") for x in makers[:3]))
    if res["rooms"]:
        lines.append("- Rooms: " + ", ".join(x["room"] for x in res["rooms"]))
    return _with_review("\n".join(lines), res) + FOOTER


def _status(res: dict) -> str:
    rd, rec = res["readiness"], res["record"]
    lines = [f"**Bid readiness: {rd.get('level') or 'not checked'}**"]
    for c in rd["left_to_do"][:8]:
        lines.append(f"- {c['label']}: {c['detail']}")
    counts = rec.get("review_counts") or {}
    lines.append(f"\n**Project record:** {counts.get('conflicts', 0)} conflict(s) between documents, "
                 f"{counts.get('unresolved', 0)} unresolved item(s).")
    for u in rec.get("top_open_items") or []:
        lines.append(f"- {u['about']}: {u['why']}")
    if rec.get("coverage_failures"):
        lines.append("- Not read: " + "; ".join(rec["coverage_failures"]))
    return "\n".join(lines)


def _schedule(res: dict) -> str:
    out = []
    want = res.get("want")
    if res.get("sheets_named") and res.get("say"):
        out.append(res["say"])
    for r in (res.get("rows_asked") or [])[:4]:
        out.append(f"**{r.get('row') or 'Row'}** on the {_where(r)} prints {', '.join(r['printed'])}: "
                   + _cells(r["cells"], skip=r.get("row") or "") + "".join("\n" + x for x in _row_extras(r)))
    for s in res["schedules"]:
        head = (f"**{s['schedule']}** ({s['sheet']}): {s['row_count']} row{'s' if s['row_count'] != 1 else ''}"
                + (" (all listed)" if s.get("all_rows_listed") and want in ("types", "rows", "count") else ""))
        lines = [head]
        if s.get("say_view"):
            lines.append(f"- **Views:** {s['say_view']}")
        elif s.get("views_on_sheet") and len(s["views_on_sheet"]) > 1:
            lines.append(f"- The legend is shared by {len(s['views_on_sheet'])} views of {s['sheet']}: "
                         + "; ".join(s["views_on_sheet"][:8]) + ". Each row says the views its tags are drawn in.")
        if s.get("read_by"):
            lines.append(f"- Read from {s['read_by']}")
        if s.get("row_count_check"):
            lines.append(f"- **Check:** {s['row_count_check']['say']}")
        if s.get("same_key_rows"):
            lines.append("- Rows printed with the same key are separate rows: " + ", ".join(
                f"{k} ×{n}" for k, n in s["same_key_rows"].items()))
        if s.get("excluded_rows"):
            lines.append(f"- Excluded rows (not counted): {', '.join(s['excluded_rows'])}")
        if want in ("count", "hardware") or s.get("hardware_sets"):
            lines.append("- " + ", ".join(s["keys"][:60]))
        if s.get("hardware_sets") and want in ("hardware", "count", "rows"):
            for k, x in s["hardware_sets"].items():
                lines.append(f"- Hardware set {k}: {x['count']} — {', '.join(x['doors'])}")
        for col, groups in (s.get("by_column") or {}).items():
            if want in ("count", "types", "rows") and len(groups) > 1:
                lines.append(f"- By {col.title()}: " + "; ".join(f"{k} {x['count']}" for k, x in list(groups.items())[:20]))
        if want in ("types", "rows") or (want == "count" and not s.get("hardware_sets") and s["row_count"] <= 30):
            dup = s.get("same_key_rows") or {}
            for r in s["rows"][:40]:
                label = (f"Row {r.get('n')} ({r['row'] or 'no key'})" if (r["row"] or "(blank)") in dup
                         else r["row"] or f"Row {r.get('n')}")
                lines.append(f"- {label}: {_cells(r['cells'], skip=r['row'])}")
                if r.get("drawn_in_views"):
                    lines.append("  - Drawn in: " + "; ".join(r["drawn_in_views"][:8]))
                if r.get("view_check"):
                    lines.append(f"  - **Check:** {r['view_check']}")
                lines += _row_extras(r)
            if len(s["rows"]) > 40:
                lines.append(f"- … {len(s['rows']) - 40} more rows of this schedule are in the record (not shown here)")
        for g in (s.get("rows_not_drawn_in_view") or [])[:20]:
            lines.append(f"- Not drawn in {', '.join(s.get('view_asked') or [])}: {g['row']}"
                         + (f" \"{g['text'][:200]}\"" if g.get("text") else "")
                         + (f" (drawn in: {'; '.join(g['drawn_in'][:4])})" if g.get("drawn_in") else ""))
        for col, total in (s.get("totals") or {}).items():
            lines.append(f"- Total {col.title()}: {total:g}")
        if s.get("rows_truncated"):
            lines.append(f"- … {s['rows_truncated']} more rows")
        out.append("\n".join(lines))
    if res.get("item_type"):
        # an item type: no other schedule stands in for it; what else the record holds on it
        if res.get("say"):
            out.insert(0, res["say"])
        extra = []
        for d in res.get("doors_asked") or []:
            row = d.get("row")
            extra.append(f"- Door {d['mark']}: " + (f"{row['schedule']} ({row['sheet']}): {_cells(row['cells'], skip=row['row'], limit=12)}"
                                                    if row else "no schedule row"))
        across = res.get("across_schedules") or {}
        for r in (across.get("rows") or [])[:10]:
            extra.append(f"- {_where(r)}, row {r.get('row') or '?'}" + (f" ({r['mark']})" if r.get("mark") and r["mark"] != r.get("row") else "")
                         + f": {_cells(r['cells'], skip=r['row'], limit=14)}")
        listed = {s.get("schedule") for s in res.get("schedules") or []} | {r.get("id") for r in across.get("rows") or []}
        for it in (across.get("items") or [])[:6]:
            others = [r for r in it.get("rows") or [] if r.get("schedule") not in listed and r.get("id") not in listed]
            more = union_lines({k: val for k, val in it.items() if k in ("named_in", "served_by", "linked", "fields", "not_printed")}
                               | {"_others": others}, it.get("mark") or "")
            if more:
                extra.append(f"- {it.get('mark')} on every schedule:")
                extra += ["  " + x for x in more]
        for p in (res.get("drawing_products") or [])[:4]:
            extra.append(f"- Product on {p.get('sheet') or '?'} ({p['item_type']}): \"{p['text'][:200]}\""
                         + (" (basis of design)" if p.get("basis_of_design") else "")
                         + (f" (printed under the heading {p['printed_under']})" if p.get("printed_under") else ""))
        for o in (res.get("openings") or [])[:20]:
            extra.append(f"- {o['mark']}: {o.get('said') or ''}" + (f" (on {_sheet_list(o.get('sheets'))})" if o.get("sheets") else ""))
        for sp in (res.get("specification") or [])[:3]:
            prod = "; ".join(p["text"] + (" (basis of design)" if p.get("role") == "basis_of_design" else "")
                             for p in (sp.get("products") or [])[:3])[:300]
            extra.append(f"- Specification {sp['section']} {sp.get('title') or ''}".rstrip() + (f": {prod}" if prod else ""))
        for d in (res.get("details") or [])[:8]:
            extra.append(f"- Detail {d.get('ref')} {d.get('title') or ''}".rstrip()
                         + (": " + "; ".join(c["text"] for c in d.get("callouts") or [])[:700] if d.get("callouts") else ""))
        for m in (res.get("mentions") or [])[:8]:
            extra.append(f"- {m['kind'].replace('_', ' ').title()} on {m.get('sheet') or '?'}: \"{m['text'][:200]}\"")
        for cl in (res.get("spec_clauses") or [])[:3]:
            extra.append(f"- Specification {cl.get('section') or ''} ({cl.get('sheet') or '?'}): \"{cl['text'][:200]}\"")
        if extra:
            out.append("**Also in the record:**\n" + "\n".join(extra))
    if res.get("hardware_set_contents") and want == "hardware":
        out.append("**Hardware sets:** " + "; ".join(f"{h['set']}" + (f" ({', '.join(h['schedules'])})" if h["schedules"] else "")
                                                     for h in res["hardware_set_contents"]))
    return _with_review("\n\n".join(out), res) + FOOTER


def _count(res: dict) -> str:
    what = ", ".join(res.get("marks") or []) or "that"
    where = f" in {', '.join(res['rooms'][:8])}" if res.get("rooms") else ""
    on = f" on {', '.join(res['sheets'])}" if res.get("sheets") else ""
    if res.get("printed_callouts") and not res.get("canvas"):
        return "\n".join(callout_lines(res["printed_callouts"])) + FOOTER
    if res.get("status") == "ok":
        lines = [f"**Counted on the canvas{on}{where}** (" + (res.get("sheets_why") or "every sheet") + "):"]
        by = {}
        for c in res["canvas"]:
            by.setdefault((c["mark"], c["condition"]), []).append(c)
        for (mark, cond), items in by.items():
            q = ", ".join(f"{x['value']:,.0f} {x['unit'] or 'ea'} {x['status']} on {x['sheet']}" for x in items
                          if isinstance(x.get("value"), (int, float)))
            lines.append(f"- {mark}" + (f" ({cond})" if cond != mark else "") + f": {q or 'no quantity yet'}")
        if any(c.get("status") == "pencil" for c in res["canvas"]):
            lines.append("_Pencil counts are proposals until you accept them._")
        if res.get("canvas_on_other_sheets"):
            lines.append("Also on the canvas on other sheets (not counted here): " + ", ".join(
                f"{c['mark']} {c['value']:,.0f} on {c['sheet']}" for c in res["canvas_on_other_sheets"][:10]
                if isinstance(c.get("value"), (int, float))) + ".")
        return "\n".join(lines) + FOOTER
    if res.get("printed_count"):
        lines = _printed_count_lines(res, on)
        lines.append(f"Nothing is taken off for this{on} on the canvas yet; the takeoff counts the symbols themselves.")
    else:
        lines = [f"Nothing is taken off for {what}{on}{where} yet, so there is no counted quantity to give."]
        if res.get("untagged_say"):
            lines.append(res["untagged_say"])
    if res.get("canvas_on_other_sheets"):
        lines.append("The canvas does hold counts on other sheets: " + ", ".join(
            f"{c['mark']} {c['value']:,.0f} on {c['sheet']}" for c in res["canvas_on_other_sheets"][:10]
            if isinstance(c.get("value"), (int, float))) + ".")
    for s in res.get("scheduled_counts") or []:
        lines.append(f"The {s['schedule']} ({s['sheet']}) lists: " + "; ".join(f"{k.title()} {v:g}" for k, v in s["totals"].items()) + ".")
    tags = res.get("printed_tags") or []
    if tags:
        lines.append("The record holds these printed tags (tags only: an untagged symbol is not in them, so this is not a count):")
        for t in tags[:12]:
            parts = [f"{n} on {s}" for s, n in t["tags_by_sheet"].items()] + [f"{n} in {r}" for r, n in t["tags_in_rooms"].items()]
            lines.append(f"- {t['mark']}: " + ", ".join(parts[:8]))
    lines += callout_other_lines(res.get("printed_callouts_other_status") or {})
    sheet = res.get("offer_sheet") or ", ".join(res.get("sheets") or [])
    lines.append(f"Say **take off** and I'll run the takeoff{(' on ' + sheet) if sheet else ''}: it proposes pencil markers for "
                 "you to review.")
    return "\n".join(lines)


def _callout_where(x: dict) -> str:
    bits = [f"STA {x['station']}" + (f", {x['offset']}" if x.get("offset") else "") if x.get("station") else "",
            x.get("label") or "", f"rim {x['rim']}" if x.get("rim") and not x.get("station") else ""]
    where = ", ".join(b for b in bits if b) or "no station or label printed"
    return where + " — " + ", ".join(x.get("sheets") or [])


def callout_lines(c: dict) -> list[str]:
    """count_facts' callout count: the total the callouts state, each instance with its station / label and sheets and
    its printed text, what was not counted (another status, unconfirmed words), and the limit of a callout count."""
    status = c.get("status_asked") if c.get("status_asked") not in ("", "any", None) else ""
    item = " ".join(x for x in (status, re.sub(r"^(?:new|proposed|existing)\s+", "", str(c.get("item") or ""), flags=re.I)) if x)
    n = c.get("total") or 0
    searched = f" (searched {' / '.join(c['searched'][:6])})" if c.get("searched") else ""
    per = c.get("without_location") or {}
    if per and len(per) > 1:
        lines = [f"**{n:g} callouts for {item} printed** ({'; '.join(f'{s}: {k:g}' for s, k in per.items())}){searched}. "
                 "They print no station or label, so an item shown on more than one of these sheets (a plan and an "
                 "enlarged plan) is listed once per sheet: check before using the total."]
    else:
        lines = [f"**{n:g} {item} printed** — counted from the callouts that name it{searched}:"]
    for x in c.get("instances") or []:
        q = x.get("qty") or 1
        lines.append(f"- {(str(q) + ' at ') if q > 1 else ''}{_callout_where(x)} ({x.get('status')}): \"{clip(x.get('text'), 200)}\"")
    if not status and c.get("by_status") and len(c["by_status"]) > 1:
        lines.append("By status: " + "; ".join(f"{k} {v:g}" for k, v in c["by_status"].items()) + ".")
    for x in c.get("also_printed_without_location") or []:
        lines.append(f"- Also printed without a station or label (may be one of the above): \"{clip(x.get('text'), 160)}\" — "
                     + ", ".join(x.get("sheets") or []))
    others = c.get("not_counted_other_status") or []
    if others:
        lines.append("Not counted (another status): " + "; ".join(
            f"{x.get('status')} at {_callout_where(x)} \"{clip(x.get('text'), 90)}\"" for x in others[:6]) + ".")
    for x in c.get("unconfirmed") or []:
        lines.append(f"- Unconfirmed (the callout does not print {', '.join(x.get('not_printed') or [])}): "
                     f"{_callout_where(x)} \"{clip(x.get('text'), 140)}\"")
    if c.get("partial"):
        lines.append("_The bounded read stopped before every sheet was read; the count may be incomplete._")
    lines.append("_A callout count: each instance is a callout printed on the drawings (plan and profile callouts of one "
                 "station count once). An item drawn without a callout is not in it; say **take off** to count the "
                 "symbols._")
    return lines


def callout_other_lines(o: dict) -> list[str]:
    """Callouts that name the item but are not its count: printed with another status only, or with no quantity,
    station or label."""
    out = []
    bare = o.get("without_quantity_or_location") or []
    if bare:
        out.append("Printed callouts name it without a quantity, station or label (listed, not a count): " + "; ".join(
            f"\"{clip(x.get('text'), 90)}\" ({', '.join(x.get('sheets') or [])})" for x in bare[:6]) + ".")
    others = o.get("not_counted_other_status") or []
    if others:
        out.append(f"The callouts print it only as another status than asked ({o.get('status_asked')}): " + "; ".join(
            f"{x.get('status')} at {_callout_where(x)} \"{clip(x.get('text'), 90)}\"" for x in others[:6]) + ".")
    return out


def _printed_count_lines(res: dict, on: str) -> list[str]:
    """count_facts' printed tags on the sheets asked, the schedule's quantity beside them, and the marks with no tag."""
    lines = [f"**Printed tags{on}** (each tag printed on the plan is one tagged item; schedule, legend and note text on "
             "the sheet is not counted):"]
    for m in res["printed_count"][:16]:
        if not m.get("total") and not m.get("variants_total"):
            continue
        parts = []
        for s in m.get("on_sheets") or []:
            if not s.get("tags") and not s.get("variants"):
                continue
            bit = f"{s['tags']} on {s['sheet']}" if s.get("tags") else f"none printed as {m['mark']} on {s['sheet']}"
            if s.get("variants"):
                bit += " (also printed with a suffix: " + ", ".join(f"{k} {n}" for k, n in s["variants"].items()) + ")"
            if s.get("printed_as"):
                bit += f" (printed as {s['printed_as']})"
            if s.get("glued_to_text"):
                bit += " (" + ", ".join(f"{g['count']} read run together with nearby text as \"{g['printed']}\""
                                        for g in s["glued_to_text"]) + ")"
            if s.get("unread_prefix"):
                bit += (f"; {s['unread_prefix']['count']} more tag(s) printed as \"{s['unread_prefix']['printed']}\" with "
                        "the number unreadable, check them on the sheet")
            if s.get("in_views"):
                bit += " (" + ", ".join(f"{x['tags']} in {x['view']}" + (f", a view that also prints {' / '.join(x['view_prints'])}"
                                                                         " (check which items it covers)"
                                                                         if x.get("view_prints") else "")
                                        for x in s["in_views"][:6]) + ")"
            for x in s.get("typical_views") or []:
                bit += f"; {x['tags']} more in {x['view']}, a typical view repeating a condition drawn elsewhere (not added)"
            parts.append(bit)
        name = m.get("printed") or m["mark"]
        desc = m.get("description") or ""
        if m.get("type_view"):
            desc = f"type defined by {m['type_view']}" + (f": {m['type_description']}, as printed" if m.get("type_description") else "")
        lines.append(f"- {name}" + (f" ({desc})" if desc else "") + (f" (the schedules also list it as {', '.join(m['also_listed_as'])})"
                                    if m.get("also_listed_as") else "") + ": " + "; ".join(parts))
    for c in res.get("schedule_check") or []:
        if c.get("scheduled_qty") is None:
            continue
        head = (f"- Schedule, {c['mark']}: the {c.get('schedule') or 'schedule'}"
                + (f" ({c['schedule_sheet']})" if c.get("schedule_sheet") else "")
                + f" {c.get('qty_column') or 'quantity'} prints {c['scheduled_qty']:g}")
        if c.get("not_compared"):
            lines.append(f"{head} (not compared: {c['not_compared']}).")
        else:
            lines.append(f"{head}; the {', '.join(c.get('plans_checked') or [])} plans print "
                         f"{c.get('tags_on_all_plans_of_discipline')} tag(s) "
                         + ("(agrees)." if c.get("agrees") else "(**they disagree**: check before using either)."))
    if any(m.get("type_view") for m in res["printed_count"]):
        lines.append("The types view's own labels are its definition and are not counted.")
    for x in res.get("type_tags_not_counted_on") or []:
        lines.append(f"{x['sheet']} also prints {x['tags']} of these tag(s), not counted: {x['why']}.")
    if res.get("only_in_other_views_say"):
        lines.append(res["only_in_other_views_say"])
    if res.get("untagged_say"):
        lines.append(res["untagged_say"])
    return lines


def _quantities(res: dict) -> str:
    scope = res.get("scope") or "this scope"
    rows = res.get("quantities") or []
    if res.get("status") != "ok" or not rows:
        return (f"Nothing is measured for the {scope} yet, so there is no quantity to give. Say **take off** and I'll run "
                f"the {scope} takeoff: it proposes pencil quantities for you to review.")
    lines = [f"**Measured {scope} on the canvas:**"]
    totals: dict = {}
    for r in rows:
        if not isinstance(r.get("value"), (int, float)):
            continue
        lines.append(f"- {r['condition']}" + (f" ({r['code']})" if r.get("code") and r["code"] != r["condition"] else "")
                     + f": {r['value']:,.1f} {r.get('unit') or ''} {r.get('status') or ''} on {r.get('sheet') or '?'}")
        totals[r.get("unit") or ""] = totals.get(r.get("unit") or "", 0.0) + float(r["value"])
    if len(rows) > 1:
        lines.append("Total: " + "; ".join(f"{v:,.1f} {u}".strip() for u, v in totals.items()))
    if any(r.get("status") == "pencil" for r in rows):
        lines.append("_Pencil quantities are proposals until you accept them._")
    return "\n".join(lines) + FOOTER


def offer(res: dict) -> list[str]:
    """The one-click follow-up for a count with nothing taken off: the takeoff on the sheets the ask pointed at."""
    if res.get("status") != "not_taken_off":
        return []
    if res.get("scope"):
        return [f"Take off the {res['scope']}"]
    what = re.sub(r"^(?:count|how\s+many)\s+(?:the\s+)?", "", str(res.get("query") or ""), flags=re.I).rstrip("?. ")
    what = re.split(r"\s+(?:on|in|are|is)\s+", what, maxsplit=1)[0][:40] or "it"
    sheet = res.get("offer_sheet") or (res.get("sheets") or [""])[0]
    return [f"Take off the {what}" + (f" on {sheet}" if sheet else "")][:1]


def _sheets(res: dict) -> str:
    lines = []
    if res.get("specifications") and res.get("say"):
        lines.append(f"Specifications: {res['say']}")
    for n in res.get("named_sheets") or []:
        lines.append(f"- {n['say']}.")
        c = n.get("contents") or {}
        if c.get("views"):
            lines.append(f"  - Views: {'; '.join(c['views'][:10])}")
        if c.get("schedules"):
            lines.append("  - Schedules printed on it: " + "; ".join(
                f"{s['title']} ({s['rows']} rows" + (", read from the ruled grid" if s.get("read_by") else "") + ")"
                for s in c["schedules"][:12]))
        elif "schedules" in c:
            lines.append("  - No schedule printed on it is in the record")
        if c.get("legends"):
            lines.append("  - Legends: " + "; ".join(f"{x['legend']} ({x['entries']} entries)" for x in c["legends"][:8]))
        if c.get("abbreviation_list_entries"):
            lines.append(f"  - Abbreviation list: {c['abbreviation_list_entries']} entries")
    if res.get("say") and not res.get("sheets") and not res.get("specifications"):
        lines.append(res["say"])
    for f in res.get("found_on") or []:
        lines.append(f"- {f['what']}: " + (f"{f['sheet']}" if f.get("sheet") else _sheet_list(f.get("sheets"))))
    if res.get("sheets") and (not res.get("found_on") or res.get("disciplines") or res.get("levels") or res.get("plan_types")):
        lines.append(f"**{res['count']} sheet{'s' if res['count'] != 1 else ''}**")
        for s in res["sheets"][:60]:
            lines.append(f"- {s['sheet']} — {s.get('title') or ''}" + (f" ({', '.join(s['views'][:2])})" if s.get("views") else "")
                         + (" [number from the drawing index; not read on the sheet]" if s.get("number_basis") else ""))
    if res.get("index_note") and res.get("sheets"):
        lines.append(f"Note: {res['index_note']}")
    return "\n".join(lines) + FOOTER


def _notes(res: dict) -> str:
    """note_facts: each note word for word, with its number, heading and sheet."""
    lines = []
    if res.get("ambiguous"):
        lines.append(f"_{res['ambiguous']}._")
    for n in res.get("notes") or []:
        head = f" ({n['heading'].title()})" if n.get("heading") else ""
        label = ("Keynote" if n.get("kind") == "keynote" else "Note") + (f" {n['number']}" if n.get("number") else "")
        lines.append(f"**{label}** — {n.get('sheet') or '?'}{head}, as printed:")
        lines.append(_quote(n.get("text")))
        if n.get("drawn_in_views"):
            lines.append("_Drawn in: " + "; ".join(n["drawn_in_views"][:8]) + "._")
        if n.get("may_be_cut"):
            lines.append("_The record holds the first 2,000 characters of this note; the rest is on the sheet._")
    if res.get("more"):
        lines.append(f"_{res['more']} more notes match; name the sheet or heading to narrow it._")
    if res.get("say_view"):
        lines.insert(0, f"_{res['say_view']}_")
    for g in (res.get("notes_not_drawn_in_view") or [])[:12]:
        lines.append(f"- Not drawn in {', '.join(res.get('view_asked') or [])}: keynote {g['number']} ({g.get('sheet')})"
                     + (f", drawn in: {'; '.join(g['drawn_in'][:4])}" if g.get("drawn_in") else ""))
    return "\n".join(lines) + FOOTER


_MENTION_KIND = {"spec_product": "Specification product", "drawing_product": "Named on the drawings", "legend": "Legend",
                 "spec_section": "Specification section", "assembly_callout": "Section / detail callout",
                 "detail_callout": "Detail callout", "assembly_title": "Section / detail", "detail_title": "Detail",
                 "keynote": "Keynote", "note": "Note", "scope_key": "Scope key", "schedule_row": "Schedule row",
                 "spec_clause": "Specification clause"}


def _mention_line(m: dict) -> str:
    where = ", ".join(m.get("sheets") or [])
    ctx = " — ".join(x for x in (
        f"detail {m['ref']}" if m.get("ref") else "", f"section {m['section']}" if m.get("section") else "",
        m.get("heading") if m.get("heading") and m.get("kind") in ("legend", "schedule_row", "note", "keynote", "drawing_product")
        else "") if x)
    return (f"- {_MENTION_KIND.get(m['kind'], m['kind'])}" + (f" {m['number']}" if m.get("number") else "")
            + (f" ({ctx})" if ctx else "") + (f", {where}" if where else "")
            + f": \"{m['text'][:300]}\"" + (" (basis of design)" if m.get("basis_of_design") or m.get("role") == "basis_of_design" else "")
            + (f" — rooms: {', '.join(m['rooms'])}" if m.get("rooms") else "")
            + (f" — tagged on {', '.join(m['drawn_on'])}" if m.get("drawn_on") else "")
            + (f" — drawn in: {'; '.join(m['drawn_in_views'][:6])}" if m.get("drawn_in_views") else ""))


def _product(res: dict) -> str:
    """product_facts: every printed mention of the product or system, as printed, with its sheet (and detail)."""
    lines = [f"**Printed mentions of {' '.join(w.lower() for w in res.get('words') or []) or 'it'}** "
             f"({len(res.get('mentions') or [])}, on {_sheet_list(res.get('sheets'))}):"]
    lines += [_mention_line(m) for m in res.get("mentions") or []]
    if res.get("say"):
        lines.append(f"_{res['say']}_")
    if res.get("keynotes_drawn_in_view"):
        lines.append(f"**Keynotes drawn in {', '.join(res.get('view_asked') or [])}:**")
        lines += [f"- Keynote {d['number']} ({d['sheet']}): \"{d['text'][:300]}\"" for d in res["keynotes_drawn_in_view"][:24]]
    if res.get("say_view"):
        lines.append(f"_{res['say_view']}_")
    for g in (res.get("keynotes_not_drawn_in_view") or [])[:12]:
        lines.append(f"- Not drawn in {', '.join(res.get('view_asked') or [])}: keynote {g.get('number')} "
                     f"({', '.join(g.get('sheets') or [])}): \"{g['text'][:200]}\""
                     + (f" — drawn in: {'; '.join(g['drawn_in'][:4])}" if g.get("drawn_in") else ""))
    if res.get("words_never_printed"):
        lines.append(f"_The record prints no {', '.join(w.lower() for w in res['words_never_printed'])}; these mentions match "
                     "the other words only._")
    return "\n".join(lines) + FOOTER


def _assembly(res: dict) -> str:
    """assembly_facts: each section / detail with its printed callouts in printed order, then the notes that name it."""
    lines = []
    if res.get("say"):
        lines.append(res["say"])
    for a in res.get("assemblies") or []:
        lines.append(f"**{a.get('title')}** (detail {a.get('ref')}" + (f", {a['scale']}" if a.get("scale") else "") + ")")
        if a.get("layers"):
            lines.append("Callouts printed on it (as printed, top to bottom; the drawing shows the build-up order):")
            lines += [f"- {x['text']}" for x in a["layers"]]
        else:
            lines.append("- No callout text is printed inside this view in the record.")
        for k in a.get("keynotes") or []:
            lines.append(f"- Keynote {k['key']}: {k['text']}")
        if a.get("more_callouts"):
            lines.append(f"- … {a['more_callouts']} more callouts on the sheet")
        if a.get("codes_named"):
            lines.append(f"- Marks it names: {', '.join(a['codes_named'])}")
        if a.get("referenced_from"):
            lines.append(f"- Referenced from {_sheet_list(a['referenced_from'])}")
        lines.append("")
    if res.get("more"):
        lines.append("Also in the set: " + "; ".join(f"{x['ref']} {x['title']}" for x in res["more"]))
    if res.get("printed_mentions"):
        lines.append("**Printed elsewhere about it:**")
        lines += [_mention_line(m) for m in res["printed_mentions"]]
    return "\n".join(lines).strip() + FOOTER


def _quote(text: str) -> str:
    """Printed text as a quote block, word for word (line breaks of the drawing kept)."""
    return "\n".join("> " + ln for ln in str(text or "").strip().splitlines() if ln.strip())


def _alternate_lines(res: dict) -> list[str]:
    """Bid alternates: each one's printed text verbatim with its sheet, its itemised scope lines (quantity and unit as
    printed), then the plan notes that tag the alternate's work."""
    alts = [f for f in res.get("facts") or [] if isinstance(f, dict) and f.get("topic") == "alternate"]
    lines = []
    for f in [a for a in alts if a.get("role", "definition") == "definition"][:12]:
        where = f.get("sheet_no") or "?"
        also = f" (also printed on {_sheet_list(f['also_printed_on'])})" if f.get("also_printed_on") else ""
        lines.append(f"**{f.get('qualifier') or 'Alternate'}** — {where}{also}, as printed:")
        lines.append(_quote(f.get("text") or f.get("quote") or f.get("value")))
        items = f.get("scope_items") or []
        if items and (any(it.get("qty") for it in items) or not f.get("text")):
            lines.append("Scope lines:")
            group = None
            for it in items[:40]:
                if it.get("group") and it["group"] != group:
                    group = it["group"]
                    lines.append(f"- {group}:")
                qty = (f" [{it['qty']} {it.get('unit') or ''}".rstrip() + "]") if it.get("qty") else ""
                lines.append(("  - " if it.get("group") else "- ") + it["text"] + qty)
    refs = [a for a in alts if a.get("role") == "plan_reference"]
    if refs:
        lines.append("Where the plans tag it:")
        for f in refs[:12]:
            n = f.get("occurrences") or 1
            lines.append(f"- {f.get('sheet_no') or '?'}: \"{f.get('text') or f.get('quote')}\"" + (f" (×{n})" if n > 1 else ""))
    return lines


def condition_lines(res: dict) -> list[str]:
    """Conditional code notes: the condition and the outcome together with the rule cited, then what the set states
    that decides it (or that it states nothing deciding). Never the requirement without its condition."""
    out = []
    for f in [f for f in res.get("facts") or [] if isinstance(f, dict) and f.get("topic") == "code_condition"][:10]:
        cond, req = str(f.get("condition") or "").strip(), str(f.get("requirement") or "").strip()
        if not cond or not req:
            continue
        cond = cond if re.match(r"^(?:if|where|when|unless|provided)\b", cond, re.I) else f"where {cond}"
        out.append(f"- **Conditional requirement** ({f.get('sheet_no') or '?'}): {cond[:1].upper() + cond[1:].lower()} → "
                   f"{req.lower()}"
                   + (f" (per {f['rule']})" if f.get("rule") else "") + f". As printed: \"{clip(f.get('text') or f.get('quote'), 300)}\"")
        deciding = [d for d in f.get("deciding") or [] if isinstance(d, dict)]
        if deciding:
            bits = []
            for d in deciding[:4]:
                bits.append(f"{d.get('sheet_no') or '?'}: " + (d["stated"] if d.get("stated") else f"\"{clip(d.get('text'), 140)}\""))
            verdict = {"met": "the printed count meets the condition", "not met": "the printed count does not meet the condition",
                       "mixed": "printed counts disagree on whether the condition is met"}.get(f.get("decided") or "", "")
            out.append("  - This set: " + "; ".join(bits) + (f" — {verdict}" if verdict else ""))
        elif f.get("deciding_missing"):
            out.append(f"  - This set: {f['deciding_missing']}; whether the condition applies is not stated.")
    return out


def _facts(res: dict) -> str:
    """project_facts (Track B's composite: facts[{topic, value, unit, qualifier, sheet_no, quote}], conflicts)."""
    lines = _alternate_lines(res)
    if res.get("explain"):
        lines.append(f"_{res['explain']}_")
    # one line per distinct fact, with every sheet that prints it (an issue block repeats on 30 sheets)
    lines += condition_lines(res)
    groups: dict = {}
    for f in res.get("facts") or []:
        if not isinstance(f, dict) or f.get("topic") in ("alternate", "code_condition"):
            continue
        label = str(f.get("topic") or f.get("label") or f.get("field") or "").replace("_", " ")
        val = " ".join(str(x) for x in (f.get("value") if f.get("value") is not None else f.get("text") or f.get("fact"),
                                        f.get("unit")) if x not in (None, ""))
        key = (label, val.upper(), str(f.get("qualifier") or "").upper())
        g = groups.setdefault(key, {"label": label, "val": val, "qualifier": f.get("qualifier"), "quote": f.get("quote"),
                                    "sheets": []})
        src = f.get("sheet_no") or (f.get("source") or {}).get("sheet") or ""
        if src and src not in g["sheets"]:
            g["sheets"].append(src)
        for o in f.get("also_printed_on") or []:
            if o not in g.setdefault("also", []) and o not in g["sheets"]:
                g["also"].append(o)
    for g in list(groups.values())[:80]:
        lines.append(f"- {g['label'].capitalize()}{': ' if g['label'] else ''}{g['val']}"
                     + (f" ({g['qualifier']})" if g.get("qualifier") else "")
                     + (f" — {_sheet_list(g['sheets'])}" if g["sheets"] else "")
                     + (f" (also printed on {_sheet_list(g['also'])})" if g.get("also") else "")
                     + (f": \"{str(g['quote'])[:160]}\"" if g.get("quote") else ""))
    sib = res.get("siblings") or []
    if sib:
        lines.append("Printed with it in the same block / table:")
        for f in sib:
            label = str(f.get("qualifier") or f.get("topic") or "").replace("_", " ")
            val = " ".join(str(x) for x in (f.get("value"), f.get("unit")) if x not in (None, ""))
            lines.append(f"- {label}: {val} — {f.get('sheet_no') or '?'}")
    svc = res.get("electrical_service") or {}
    if svc:
        if res.get("say") and not lines:
            lines.append(res["say"])
        for pn in svc.get("panels") or []:
            h = pn.get("header") or {}
            bits = [f"{k.replace('_', ' ')} {h[k]}" for k in ("voltage", "phases", "wires", "bus_rating", "main_rating",
                                                              "mains_type", "aic", "fed_from", "location") if h.get(k)]
            lines.append(f"- {'Existing' if pn.get('existing') else 'Panel'} {pn['panel']} ({pn.get('title')}, {pn.get('sheet')})"
                         + (": " + "; ".join(bits) if bits else "")
                         + (" (header only: its circuits were not read as rows)" if pn.get("read_by") == "panel_header" else ""))
        ol = svc.get("one_line") or []
        if ol:
            by = {}
            for ln in ol:
                by.setdefault(ln.get("sheet"), []).append(ln["text"])
            for sh, texts in by.items():
                lines.append(f"- One-line / riser text on {sh}: " + "; ".join(dict.fromkeys(texts))[:900])
        for fd in svc.get("feeder_schedules") or []:
            lines.append(f"- Feeder schedule: {fd['schedule']} ({fd['sheet']}, {fd['rows']} rows)")
    review = [c for c in res.get("conflicts") or [] if isinstance(c, dict) and c.get("values")
              and all(isinstance(x, dict) and "source" in x for x in c["values"])]
    for c in res.get("conflicts") or []:
        if isinstance(c, dict) and c not in review:
            vals = c.get("values") or []
            shown = " vs ".join(f"{x.get('value')}{(' ' + str(x.get('unit'))) if x.get('unit') else ''}"
                                f" ({x.get('sheet_no') or x.get('sheet') or '?'})" for x in vals if isinstance(x, dict))
            lines.append(f"- **Conflict** ({str(c.get('topic') or c.get('field') or '').replace('_', ' ')}"
                         + (f", {c['key']}" if c.get("key") == "code equivalence" else "") + "): "
                         + (shown or clip(c.get("why") or c, 200))
                         + (f" — {clip(c['why'], 400)}" if shown and c.get("why") and (c.get("rules") or c.get("topics")) else ""))
    return _with_review("\n".join(lines) or "The project record holds nothing on that.", {**res, "conflicts": review}) + FOOTER


_BOD_ASK = re.compile(r"\bbasis\s+of\s+design\b|\bbod\b|\bproducts?\b|\bmanufacturers?\b|\bmakers?\b|\bbrands?\b|"
                      r"\bmodels?\b|\bwho\s+makes\b", re.I)
_CALLOUT_HEADING = re.compile(r"[.;,]\s*$|\b(?:NOT|SEE|REFER|SHALL|PROVIDE|INDICATED|BY)\b", re.I)


def clip(text, limit: int = 240) -> str:
    """Printed text cut at a sentence or clause boundary, never mid-word; a cut is marked with "…"."""
    t = " ".join(str(text or "").split())
    if len(t) <= limit:
        return t
    head = t[:limit]
    for sep in (". ", "; ", ", ", " "):
        k = head.rfind(sep)
        if k >= limit * 0.45:
            return head[:k + (1 if sep == ". " else 0)].rstrip(" ,;") + " …"
    return head.rsplit(" ", 1)[0] + " …"


def _spec_where(x: dict) -> str:
    """Where a clause or requirement is printed: a book page as "<book> p.<n>", a drawing sheet by its number."""
    if x.get("book") and x.get("page"):
        return f"{x['book']} p.{x['page']}"
    sheet = str(x.get("sheet") or "")
    if "#" in sheet:
        name, _, page = sheet.partition("#")
        return f"{name} p.{page}"
    return sheet


def _callout_from(x: dict) -> str:
    """The label of a drawing product: the kind of entry it is (schedule row, legend, drawing callout) and a heading
    printed over it only when that heading is a heading — never words of the callout's own sentence."""
    frm = str(x.get("from") or "drawing callout")
    m = re.match(r"^(drawing callout|schedule row|legend)\s*\((.*)\)$", frm)
    if not m:
        return frm
    kind, head = m.group(1), m.group(2).strip()
    if kind == "drawing callout" and (not head or _CALLOUT_HEADING.search(head) or len(head.split()) > 6
                                      or head.upper() in str(x.get("text") or "").upper()):
        return kind
    return f"{kind} ({head})"


def _req_line(r: dict) -> str:
    under = " > ".join(r.get("under") or [])
    tail = ""
    if r.get("pointer") and not any(re.search(r"\d", v) for v in r.get("values") or []):
        tail = f"; points to the drawings (\"{r['pointer']}\"), not a value"
    where = _spec_where(r)
    return (f"- {(under + ' > ') if under else ''}{clip(r.get('text'), 300)} — {r.get('ref')}"
            + (f" ({r['article']})" if r.get("article") else "") + (f", {where}" if where else "") + tail)


def _product_what(p: dict) -> str:
    what = " ".join(str(p[k]) for k in ("manufacturer", "product") if p.get(k))
    if p.get("manufacturer") and str(p.get("product") or "").startswith(str(p["manufacturer"])):
        what = str(p["product"])        # "Armstrong World Industries, Lyra, ..." names its maker already
    return what


def _spec_lead(res: dict) -> str:
    """One direct line answering the asked property with its source, or a plain "not printed" line."""
    if res.get("where"):
        return ""
    if res.get("division_answer"):
        return f"**{res['division_answer']}**"
    q = str(res.get("query") or "")
    sections = [s for s in res.get("sections") or [] if isinstance(s, dict)]
    dp = [x for x in res.get("drawing_products_matching") or [] if isinstance(x, dict)]
    if _BOD_ASK.search(q):
        asked = {w[:5] for w in re.findall(r"[A-Z0-9]{3,}", q.upper())} - {"BASIS", "DESIG", "WHAT", "THE", "SPEC", "SPECS",
                                                                          "PRODU", "MANUF", "FOR", "WHICH", "SPECI"}
        bods = [(s, p) for s in sections for p in s.get("products") or []
                if isinstance(p, dict) and (p.get("role") == "basis_of_design" or p.get("basis_of_design"))]
        # the product of the item asked ("the rubber tile": 2.3 RT-1 RUBBER TILE), else the first in the answer
        bods.sort(key=lambda sp: -len(asked & {w[:5] for w in re.findall(r"[A-Z0-9]{3,}", " ".join(
            str(sp[1].get(k) or "") for k in ("article", "code", "product", "manufacturer")).upper())}))
        for s, p in bods[:1]:
                    return (f"**Basis of design{(' for ' + p['code']) if p.get('code') else ''}:** {clip(_product_what(p), 200)}"
                            f" — {s.get('number')} {p.get('clause') or ''}".rstrip() + f" {s.get('title') or ''}".rstrip())
        for x in dp:
            if x.get("basis_of_design"):
                return (f"**Basis of design on the drawings{(' for ' + x['code']) if x.get('code') else ''}:** "
                        f"{clip(x.get('text'), 200)} — {_callout_from(x)}, {(x.get('source') or {}).get('sheet') or '?'}")
        if any(s.get("products") for s in sections):
            return "**No basis of design is printed** for this; the products the specification names are listed below."
        if sections or dp:
            return "**No basis of design is printed** for this in the sections or drawing entries found."
    for s in sections:
        reqs = [r for r in s.get("requirements") or [] if isinstance(r, dict)]
        if reqs:
            return (f"**{s.get('number')} {s.get('title') or ''}** requires: {clip(reqs[0].get('text'), 200)} "
                    f"({reqs[0].get('ref')}" + (f"; {len(reqs) - 1} more statement(s) below)" if len(reqs) > 1 else ")"))
    if res.get("status") == "not_in_record":
        return "**Not printed:** no specification section in the record states this" + (
            "; the drawings name the entries below." if dp else ".")
    return ""


def _spec(res: dict) -> str:
    """spec_facts (Track C's composite: sections with requirement statements, products, conflicts) or the record's
    fallback. The direct answer first, then each section's requirements (never a heading alone), then what the drawings
    name, then one short coverage line."""
    lines = []
    lead = _spec_lead(res)
    if lead:
        lines.append(lead)
    if res.get("division_answer") and res.get("status") != "ok":
        for d in res.get("included_divisions") or []:
            lines.append(f"- Division {d['division']}: " + "; ".join(d.get("sections") or [])[:400])
    if res.get("where"):
        # where the specifications are: each sheet with the sections it prints, then the manuals and titled sheets
        for x in res.get("spec_locations") or []:
            lines.append(f"- {x['what']}: {x.get('sheet') or _sheet_list(x.get('sheets'))}")
        if res.get("all_sections"):
            lines.append(f"**{len(res['all_sections'])} specification sections:** "
                         + "; ".join(f"{s['number']} {s.get('title') or ''}".strip() for s in res["all_sections"][:60]))
    for s in res.get("sections") or []:
        if not isinstance(s, dict):
            continue
        number = s.get("number") or s.get("section") or ""
        lines.append(f"**{number} {s.get('title') or ''}**".rstrip("* ").rstrip() + "**"
                     + (f" ({s['source']})" if isinstance(s.get("source"), str) and s.get("source") else ""))
        reqs = [r for r in s.get("requirements") or [] if isinstance(r, dict)]
        for r in reqs[:16]:
            lines.append(_req_line(r))
        if len(reqs) > 16:
            lines.append(f"- (+{len(reqs) - 16} more requirement statements in the result)")
        shown = [str(r.get("ref") or "") for r in reqs[:16]]
        for p in (s.get("products") or [])[:6]:
            if isinstance(p, dict) and p.get("clause") and any(x.endswith(f" {p['clause']}") for x in shown):
                continue        # its clause is quoted whole in the requirements above
            if isinstance(p, dict):
                role = p.get("role") or ("basis_of_design" if p.get("basis_of_design") else "")
                lines.append(f"- Product{(' for ' + p['code']) if p.get('code') else ''}: {clip(_product_what(p), 200)}"
                             + {"basis_of_design": " (basis of design)", "alternate": " (acceptable alternate)",
                                "or_equal": " (or equal)"}.get(role, "")
                             + (f" — {p['clause']}" if p.get("clause") else ""))
            else:
                lines.append(f"- Product: {clip(p, 200)}")
        if reqs:
            continue
        for c in (s.get("clauses") or [])[:4]:
            if not isinstance(c, dict):
                continue
            body = "\n".join(ln for ln in str(c.get("text") or c.get("quote") or "").splitlines()
                             if not re.match(r"^\s*(?:PART\s+[1-3]\b[^a-z]*|\d{1,2}\.\d{1,2}\s+[^a-z]+|END OF SECTION.*)$", ln))
            if not body.strip():
                continue            # a heading alone answers nothing
            where = _spec_where(c) or (f"p. {c['page']}" if c.get("page") else "")
            lines.append(f"- {c.get('ref') or ''} \"{clip(body, 240)}\"" + (f" ({where})" if where else ""))
    dp = res.get("drawing_products_matching") or []
    if dp:
        lines.append("**Named on the drawings:**")
        for x in dp[:8]:
            if isinstance(x, dict):
                lines.append(f"- {(x.get('code') + ': ') if x.get('code') else ''}{clip(x.get('text'), 220)}"
                             + (" (basis of design)" if x.get("basis_of_design") else "")
                             + f" — {_callout_from(x)}, {(x.get('source') or {}).get('sheet') or '?'}")
    for c in res.get("conflicts") or []:
        if isinstance(c, dict) and not c.get("values"):
            lines.append(f"- **Conflict:** {clip(c.get('why') or c.get('field') or c, 240)}")
    if res.get("say"):
        lines.append(f"_{clip(res['say'], 220)}_")
    return _with_review("\n".join(lines) or "No specification section matches.",
                        {**res, "conflicts": [c for c in res.get("conflicts") or [] if isinstance(c, dict) and c.get("values")]}) + FOOTER


# ── the hand-off to the model ───────────────────────────────────────────────────────────────────────────────────────

CODE_RENDERED = ("ok", "not_taken_off")


def answered_in_code(op: str, res: dict) -> bool:
    """The record answers this completely: the reply is rendered in code, no model call. project_facts / spec_facts
    from the record's fallback always go to the model (they are matches to read, not facts)."""
    if res.get("status") not in CODE_RENDERED:
        return False
    if res.get("off_subject") or (res.get("relevance") or {}).get("level") in ("off", "partial"):
        return False          # the result does not contain the question's subject: never rendered as the answer
    if op in ("project_facts", "spec_facts") and res.get("composite") == "record_fallback":
        return False
    if res.get("compound_question"):
        return False          # the question asks more than this one composite: the model answers all of it
    if res.get("graphics_question"):
        return False          # a build-up / detail / symbol: the hand-off states what the indexed text does not show
    if res.get("status") == "not_taken_off":
        return True           # "nothing is measured yet" with the takeoff offer: a fixed statement, never a dump
    if op == "schedule_facts" and res.get("want") == "count":
        return True           # a schedule's row count is the number asked
    if op not in CODE_ANSWER_OPS:
        return False          # graded live: only a mark's or a door's own rows read as the answer; every other composite
                              # is the model's input (the model words what answers the question from it, never a dump)
    return True


# the composites whose complete, on-subject result is itself the answer (one mark's or door's rows). Live grading
# (rounds 1–4, 2026-10-28): lookup_mark 8/12 and door_facts 1/1 correct when rendered in code; project_facts 3/13,
# schedule_facts 2/8, spec_facts 0/7, count_facts 0/4, sheet_facts 4/8 — a dump of the matches is not an answer.
CODE_ANSWER_OPS = frozenset({"lookup_mark", "door_facts", "quantity_facts"})


def bounded_read(project_id: str, res: dict) -> tuple[dict, dict] | None:
    """The one targeted read the record names for a partial answer (next_read: read_sheet_text of the relevant page and
    region), run in code: (arguments, result) to seed, or None."""
    nxt = res.get("next_read") or {}
    if nxt.get("tool") != "read_sheet_text" or not (nxt.get("arguments") or {}).get("sheet_id"):
        return None
    args = dict(nxt["arguments"])
    crop = args.get("crop") or {}
    try:
        import main

        def read(q):
            return main.canvas_sheet_lines(project_id, sheet=args["sheet_id"], x0=float(crop.get("x0", 0.0)),
                                           y0=float(crop.get("y0", 0.0)), x1=float(crop.get("x1", 1.0)),
                                           y1=float(crop.get("y1", 1.0)), q=q, max_lines=300, ocr="auto",
                                           split_columns=False, _=None)
        got = read(str(args.get("q") or ""))
        if args.get("q") and isinstance(got, dict) and not got.get("lines"):
            args.pop("q")           # the word is not printed as such: the page's text, as read
            got = read("")
    except Exception as error:   # noqa: BLE001 - the model reads it itself, told why the server's read failed
        log.warning("agent v2: bounded read %s failed for %s", args, project_id, exc_info=True)
        return args, {"json": {"error": f"{type(error).__name__}: {str(error)[:200]}"}, "is_error": True}
    return args, {"json": got}


def _compact(res: dict, limit: int = 7000) -> str:
    drop = ("record_built_at", "record_state", "looked_in", "text_search", "relevance")
    text = json.dumps({k: v for k, v in res.items() if k not in drop}, separators=(",", ":"), default=str)
    return text if len(text) <= limit else text[:limit] + "…(cut; the full result is the tool's result this turn)"


def _lines_text(read: dict) -> str:
    data = (read or {}).get("json") or {}
    lines = data.get("lines") if isinstance(data, dict) else None
    if not isinstance(lines, list):
        return json.dumps(data, default=str)[:3000]
    out = []
    for x in lines[:200]:
        if not isinstance(x, dict):
            out.append(str(x))
            continue
        near = [str(n.get("text") if isinstance(n, dict) else n) for n in x.get("near") or []][:6]
        out.append(str(x.get("text") or "") + (" | near: " + " / ".join(near) if near else ""))
    return "\n".join(out)[:6000]


def handoff_note(op: str, arg: str, res: dict, intent: dict | None = None, read: tuple | None = None, *,
                 project_id: str | None = None, rec: dict | None = None) -> str:
    missing = "; ".join(res.get("missing") or []) or res.get("status")
    c = intent or {}
    lines = [HANDOFF_HEAD,
             f"- request class: {c.get('class') or 'lookup'} / {c.get('kind') or op}"
             + (f" (topic {c['topic']})" if c.get("topic") else "") + "; no write was started and none is asked for"
             if not c.get("write") else f"- request class: {c.get('class')} / {c.get('kind')}",
             f"- ran {op}({arg!r}) on the project record: status {res.get('status')}; {missing}.",
             f"- its result (also the {op} result in this turn; do not call it again):\n{_compact(res)}"]
    if read:
        args, got = read
        lines.append(f"- the record names {args.get('sheet_id')} (region {args.get('crop') or 'whole page'}) as the page for "
                     f"what is missing; the server read it (read_sheet_text, the same arguments return this):\n"
                     + ("read failed: " + str((got.get('json') or {}).get('error')) if got.get("is_error") else _lines_text(got)))
    lines += relevance_lines(op, res)
    views = view_say(res)
    if views:
        lines.append("- VIEWS: a sheet's legend is shared by the views printed on it; a keynote or legend entry applies to "
                     "a view only where its tag is drawn inside that view. Present only the entries drawn in the view "
                     "asked; name the others as not drawn in it:\n" + "\n".join(f"  - {x}" for x in views[:6]))
    lines += printed_in_room_handoff(res)
    conflicts = [x["index_conflict"]["say"] for x in res.get("named_sheets") or []
                 if isinstance(x, dict) and isinstance(x.get("index_conflict"), dict)]
    if conflicts:
        lines.append("- SHEET vs INDEX: say both, the sheet's own title first:\n" + "\n".join(f"  - {c}" for c in conflicts[:4]))
    lines += scanned_lines(arg, res, c, project_id=project_id, rec=rec)
    lines.append("- WHOLE SET: this lookup searched the whole set, not the sheet on screen; the sheet on screen steers "
                 "takeoffs only. Never narrow the answer to it or call something missing because that sheet lacks it; "
                 "name the sheet on screen first only when it is one of the sources above.")
    lines += limits_lines(arg, res, c, read)
    verbatim = verbatim_texts(res)
    if verbatim:
        lines.append("- QUOTE VERBATIM: these are printed note / alternate texts. Quote each one word for word in "
                     "quotation marks with its sheet and number (never paraphrase, shorten or drop a clause such as "
                     "\"U.N.O.\", \"AT NO ADDITIONAL COST\" or a list item):\n"
                     + "\n".join(f"  - {w}: \"{t}\"" for w, t in verbatim[:12]))
    if res.get("off_subject") or op == "text_search":
        lines.append("- handed to you to answer from the full-text passages above only: the record composite did not "
                     "answer this question. Quote or cite the passages that state it with their sheet and page, and say "
                     "plainly what none of them states. Do not repeat the search; another tool only for something these "
                     "results do not cover.")
    else:
        lines.append("- handed to you to complete the answer from these results: recite what the record holds with its "
                     "sources, complete what is missing from the page text above, name every conflict and one-letter twin "
                     "it lists, and say plainly what neither shows. Ask the person to pick when it lists candidates. Do not "
                     "repeat the discovery; another tool only for something these results do not cover.")
    return "\n".join(lines)


SCANNED_HANDOFF = 6          # scanned sheets named in the hand-off


def scanned_lines(arg: str, res: dict, intent: dict | None = None, *, project_id: str | None = None,
                  rec: dict | None = None) -> list[str]:
    """One hand-off line naming the set's scanned sheets (raster regions whose drawing text the index never read:
    project_record/text_coverage.py) of the question's discipline, or every one when the question names none. General
    sheets (G-series code, assembly and note sheets) apply to every discipline. [] when the set has none."""
    try:
        if rec is None:
            rec = _record_doc(project_id) if project_id else {}
        from reply_checks import scanned_sheets
        sheets = scanned_sheets(rec)
        if not sheets:
            return []
        c = intent or {}
        asked = set(((res.get("relevance") or {}).get("subject") or {}).get("disciplines") or ())
        if not asked:
            asked = set(subject_terms(str(c.get("arg") or arg or ""), c).get("disciplines") or ())
        if asked:
            sheets = [s for s in sheets if (_prefix_discipline(s.get("number")) or s.get("discipline") or "")
                      in asked | {"general"}]
        if not sheets:
            return []
        named = ", ".join(f"{s.get('number') or s.get('sheet_id')} (sheet_id {s.get('sheet_id')})"
                          for s in sheets[:SCANNED_HANDOFF])
        more = f" and {len(sheets) - SCANNED_HANDOFF} more" if len(sheets) > SCANNED_HANDOFF else ""
        one = len(sheets) == 1
        return [f"- SCANNED: {named}{more} {'is an image' if one else 'are images'} whose drawing text is not indexed; "
                f"read {'it as an image' if one else 'them as images'} (get_sheet_image) before saying something is not "
                "printed."]
    except Exception:   # noqa: BLE001 - the hand-off never fails over a coverage line
        log.warning("hand-off scanned sheets line failed", exc_info=True)
        return []


def printed_in_room_handoff(res: dict) -> list[str]:
    """How the labels printed in a room were placed, stated in the hand-off in code: an outline placement is inside
    the room's traced walls or measured outline; a nearest-tag placement is a lead, never verified containment."""
    labels = list(res.get("printed_in_room") or [])
    for r in res.get("rooms") or []:
        if isinstance(r, dict):
            labels += r.get("printed_in_room") or []
    if not labels:
        return []
    near = [x for x in labels if x.get("method") != "room outline"]
    out = ["- PRINTED IN ROOM: printed_in_room lists item labels a plan prints in the room, each with its sheet. Name "
           "them when the question asks what is in the room (equipment, casework, specialties), quoting the label "
           "text. An item not listed may still be drawn there (labels no rule could place are left out), so never say "
           "the room has none of something because it is not listed; say the plan is the place to check."]
    if near:
        out.append(f"- NEAREST TAG ONLY: {len(near)} of these label(s) (method 'nearest room tag (walls not traced)') "
                   "are placed only because this room's tag is the nearest one printed; the walls were not traced. "
                   "Present each as printed near the room's tag on its sheet, a lead to confirm on the plan, never as "
                   "verified to be inside the room.")
    return out


def relevance_lines(op: str, res: dict) -> list[str]:
    """The relevance gate's verdict and the full-text fallback's passages, stated in the hand-off in code: an
    off-subject composite is named as not the answer; the passages are the only text to quote for what it misses."""
    out = []
    rel = res.get("relevance") or {}
    off = res.get("off_subject_result") or {}
    if res.get("off_subject"):
        out.append(f"- OFF SUBJECT: {off.get('returned') or op} — {off.get('why') or rel.get('why')}. It is NOT the "
                   "answer to this question: never relay, quote or summarize it as covering the question.")
    elif rel.get("level") == "partial":
        out.append(f"- PARTIAL: the {op} result covers only part of the question ({rel.get('why')}): never present it "
                   "as complete; the rest comes only from the passages below or is said to be missing.")
    ts = res.get("text_search")
    if not isinstance(ts, dict):
        return out
    from agent_v2 import retrieval

    def printed() -> str:
        # what the search found: each passage under its sheet, as printed (measured 87.2% of retrievable facts against
        # 86.6% for the same passages as a table of values read from them)
        return "\n".join(retrieval.passage_lines(ts))
    terms = " / ".join(ts.get("terms") or []) or "the question's terms"
    if ts.get("expanded"):
        # the trade spellings searched for a concept the question names in other words ("freeze protection")
        terms += f" ({retrieval.expansion_line(ts['expanded'])})"
    searched = "; ".join(ts.get("searched") or []) or "the project's indexed text"
    if ts.get("error"):
        out.append(f"- FULL-TEXT SEARCH for {terms} failed ({ts['error']}): say the indexed text could not be searched; "
                   "never fill the gap.")
    elif ts.get("related") and ts.get("passages"):
        out.append(f"- ALSO PRINTED about {terms} (server-run full-text search over {searched}; passages the record "
                   "composite above does not already hold). Use any that answer the question, each with its sheet and "
                   "page; they add to the composite, never replace it:\n" + printed())
    elif ts.get("related"):
        pass
    elif ts.get("passages"):
        out.append(f"- FULL-TEXT SEARCH (server-run once, bounded, over {searched}) for {terms}: the top "
                   f"{len(ts['passages'])} passage(s) of {ts.get('matched_total', len(ts['passages']))} matching. Quote or "
                   "cite ONLY these passages, each with its sheet and page, for what the record composite does not "
                   "cover; if none of them states it, say it is not in the indexed text and what was searched:\n"
                   + printed())
    else:
        out.append(f"- FULL-TEXT SEARCH (server-run once over {searched}) found no passage printing {terms}"
                   + (f" (not searched: {'; '.join(ts['not_searched'][:6])})" if ts.get("not_searched") else "")
                   + ". Say plainly it is not in the indexed text and name what was searched; never infer it.")
    return out


def verbatim_texts(res) -> list[tuple[str, str]]:
    """(where, text) of every printed text a composite marks quote_verbatim (notes, alternates), anywhere in it."""
    out = []

    def walk(x, depth=0):
        if depth > 5 or len(out) >= 40:
            return
        if isinstance(x, dict):
            if x.get("quote_verbatim") and isinstance(x.get("text"), str) and x["text"].strip():
                where = " ".join(str(x.get(k)) for k in ("sheet", "sheet_no") if x.get(k))
                name = x.get("note") or x.get("qualifier") or (f"note {x['number']}" if x.get("number") else "")
                out.append((f"{name} ({where})".strip() if where else str(name or "printed text"),
                            " ".join(x["text"].split())[:2400]))
            for k, v in x.items():
                if k != "text":
                    walk(v, depth + 1)
        elif isinstance(x, list):
            for v in x:
                walk(v, depth + 1)
    walk(res)
    return out


# keys of a composite that describe the search, not what it found
_META_KEYS = {"status", "query", "looked_in", "searched", "missing", "sources", "suggestions", "relevant_pages", "next_read",
              "say", "record_built_at", "record_state", "conflicts", "near_keys", "compound_question", "graphics_question",
              "composite", "sheets_why", "coverage", "scope", "unit", "offer_sheet", "error", "resolved_by", "levels_asked",
              "unresolved", "total", "ambiguous", "_op"}


def found_nothing(res: dict) -> bool:
    """The composite returned nothing for what was asked: not in the record, failed, nothing measured, or a partial
    answer whose every payload is empty."""
    st = (res or {}).get("status")
    if st in ("not_in_record", "failed", "not_taken_off"):
        return True
    payload = [v for k, v in (res or {}).items() if k not in _META_KEYS]
    return st == "partial" and not any(payload)


def _read_target(arg: str, res: dict, c: dict, read: tuple | None) -> str:
    ref = (c.get("args") or {}).get("ref") or graphic_ref(" ".join(str(x or "") for x in (c.get("arg"), arg)))
    if ref:
        return ref
    page = next((p for p in res.get("relevant_pages") or [] if isinstance(p, dict) and p.get("sheet")), None)
    if page:
        return f"sheet {page['sheet']}" + (f" ({page['why']})" if page.get("why") else "")
    sid = ((res.get("next_read") or {}).get("arguments") or {}).get("sheet_id") or (read[0].get("sheet_id") if read else "")
    return f"sheet {sid}" if sid else "the sheet or detail that shows it (ask the person which, then read only that)"


def limits_lines(arg: str, res: dict, intent: dict | None = None, read: tuple | None = None) -> list[str]:
    """What the indexed record does NOT cover, stated in the hand-off in code (2026-10-28): the model says it could not
    read it from the indexed text and offers one bounded read of the named sheet or detail. Never an invented answer."""
    c = intent or {}
    graphics = bool((c.get("args") or {}).get("graphics") or res.get("graphics_question")
                    or GRAPHIC.search(" ".join(str(x or "") for x in (c.get("arg"), arg))))
    nothing = found_nothing(res)
    if not (graphics or nothing):
        return []
    target = _read_target(arg, res, c, read)
    page_text = bool(read and not read[1].get("is_error") and ((read[1].get("json") or {}).get("lines")))
    out = []
    if nothing and res.get("status") == "not_taken_off" and res.get("printed_count"):
        out.append("- NOTHING MEASURED, TAGS PRINTED: no takeoff quantity is on the canvas. printed_count holds the "
                   "printed tags of each mark on the sheets asked only (never other sheets): give them as printed tag "
                   "counts per sheet with any schedule_check disagreement, say a symbol drawn without a tag is not in "
                   "them" + (", say plainly which marks have no printed tag (untagged)" if res.get("untagged") else "")
                   + ", and offer the takeoff to count the symbols.")
    elif nothing and res.get("status") == "not_taken_off":
        out.append("- NOTHING MEASURED: no takeoff quantity for this is in the record or on the canvas. Give no number "
                   "for it (printed tags or schedule rows are not a measured quantity); offer the takeoff as the next "
                   "step.")
    elif nothing:
        out.append("- NOT IN THE INDEXED RECORD: the project record returned nothing for what was asked (status "
                   f"{res.get('status')}). "
                   + ("Only if the page text or a full-text passage above prints it word for word, quote it with its "
                      "sheet; otherwise " if page_text or (res.get("text_search") or {}).get("passages") else "")
                   + "say plainly that you could not read it from the indexed text, and offer one bounded read of "
                   f"{target}. Never infer, estimate or fill it in from typical practice.")
    if graphics:
        out.append("- NEEDS THE DRAWING'S GRAPHICS: this asks for a detail's or section's layers, an assembly build-up or "
                   "a symbol / hatch meaning. The indexed record and the page text hold printed words only, not "
                   "linework, hatches or symbols, so it is not in the indexed record unless a schedule, legend, note or "
                   "spec above prints it. Recite only what is printed, with its sheet; for the rest say you could not "
                   f"read it from the indexed text and offer a bounded read (get_sheet_image) of {target}. Never name a "
                   "layer, material, thickness or meaning that is not printed.")
    return out
