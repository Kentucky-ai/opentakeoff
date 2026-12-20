"""Document tools use the same backend evidence service as the browser."""

SOURCE={'type':'string','pattern':'^[a-f0-9]{64}$','description':'Current uploaded specification source SHA-256 from get_spec_index.'}
OFFSET={'type':'integer','minimum':0}
MORE_QUOTES=11   # one call verifies a whole answer's quotations: one quote per model round cost 10 rounds (held-out set 9)


def schema(properties,required=()):
    return {'type':'object','properties':properties,'required':list(required),'additionalProperties':False}


TOOLS=[
 {'name':'get_spec_requirements','description':'List source-backed requirement proposals and the active work-package ID/stamp. Unreviewed interpretations are not facts or accepted estimate scope. Page with next_offset.',
  'input_schema':schema({'offset':OFFSET,'limit':{'type':'integer','minimum':1,'maximum':40},'budget':{'type':'integer','minimum':1024,'maximum':12000}}),
  'method':'GET','path':'/api/projects/{project_id}/specifications/requirements','kind':'read'},
 {'name':'read_spec_requirement','description':'Read one proposed or human-reviewed interpretation with exact source references and remaining gaps. Original quotes are read separately with read_spec_clause. can_use does not grant estimate-write authority; interpretation_verified and scope_complete stay false.',
  'input_schema':schema({'requirement_id':{'type':'string','pattern':'^spec-requirement-[a-f0-9]{64}$'}},('requirement_id',)),
  'method':'GET','path':'/api/projects/{project_id}/specifications/requirements/{requirement_id}/context','path_args':('requirement_id',),'kind':'read'},
 {'name':'propose_spec_requirement','description':'Save a source-backed interpretation for HUMAN review, across all trades. First read the exact source and governing clauses. Copy source spans verbatim; keep interpretation separate, preserving qualifiers. This saves a proposal, never accepts requirements or changes estimates. Use the current package ID/stamp from get_spec_requirements.',
  'input_schema':schema({'work_package_id':{'type':'string','pattern':'^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$'},
    'work_package_stamp':{'type':'string','pattern':'^[a-f0-9]{64}$'},'interpretation':{'type':'string','minLength':1,'maxLength':1500},
    'category':{'type':'string','enum':['material','execution','performance','testing','submittal','warranty','responsibility','scheduling','quality','other']},
    'spans':{'type':'array','minItems':1,'maxItems':12,'items':schema({'source_sha256':SOURCE,
      'generation_id':{'type':'string','pattern':'^generation-[a-f0-9]{64}$'},'clause_id':{'type':'string','pattern':'^clause-[a-f0-9]{64}$'},
      'start_offset':OFFSET,'end_offset':{'type':'integer','minimum':1},'quote':{'type':'string','minLength':1,'maxLength':4000}},
      ('source_sha256','generation_id','clause_id','start_offset','end_offset','quote'))},
    'operation_id':{'type':'string','pattern':'^[A-Za-z0-9_-]{1,80}$'}},
    ('work_package_id','work_package_stamp','interpretation','category','spans','operation_id')),
  'method':'POST','path':'/api/projects/{project_id}/specifications/requirements','kind':'write'},
 {'name':'get_spec_instructions','description':'List human-confirmed project instructions with current source/scope status. Page with next_offset. These records preserve user direction; they never bypass tool authorization, paid-work approval or estimate acceptance. Read an instruction by ID before using it.',
  'input_schema':schema({'offset':OFFSET,'limit':{'type':'integer','minimum':1,'maximum':40},
    'budget':{'type':'integer','minimum':1024,'maximum':12000}}),
  'method':'GET','path':'/api/projects/{project_id}/specifications/instructions','kind':'read'},
 {'name':'read_spec_instruction','description':'Read one current, human-confirmed instruction for the active work package, with source generation/clause/span references. Original source text remains available through read_spec_clause; this is user direction, not a certified interpretation or permission to bypass normal action gates. Revoked/stale instructions are refused.',
  'input_schema':schema({'instruction_id':{'type':'string','pattern':'^spec-instruction-[a-f0-9]{64}$'}},('instruction_id',)),
  'method':'GET','path':'/api/projects/{project_id}/specifications/instructions/{instruction_id}/context','path_args':('instruction_id',),'kind':'read'},
 {'name':'quote_spec_clause','description':'Verify an exact quotation against a current indexed specification clause. Copy quote verbatim, preserving negation/numbers/units. Returns original page/block citations and exact extracted-clause line/Unicode offsets; these are not printed PDF line numbers. Repeated text requires start_offset. The server sets the response budget (pass none); quote every answering clause in ONE call: the first in clause_id/quote, the rest in more. context_clauses carries the governing context clauses verbatim when they fit (context_clauses_complete): read_spec_clause only the ones it lacks. Text matching does not certify OCR accuracy or contractual interpretation. Read governing context before a scope decision.',
  'input_schema':schema({'source_sha256':SOURCE,'generation_id':{'type':'string','pattern':'^generation-[a-f0-9]{64}$'},
    'clause_id':{'type':'string','pattern':'^clause-[a-f0-9]{64}$'},'quote':{'type':'string','minLength':1,'maxLength':4000},
    'start_offset':OFFSET,'budget':{'type':'integer','minimum':1024,'maximum':12000},
    'more':{'type':'array','maxItems':MORE_QUOTES,'description':'Further quotes from the same source and generation, verified in this one call (each result in more_quotes).',
      'items':schema({'clause_id':{'type':'string','pattern':'^clause-[a-f0-9]{64}$'},'quote':{'type':'string','minLength':1,'maxLength':4000},
        'start_offset':OFFSET},('clause_id','quote'))}},('source_sha256','generation_id','clause_id','quote')),
  'method':'GET','path':'/api/projects/{project_id}/specifications/quote','kind':'read'},
 {'name':'read_spec_clause','description':'Read an exact source clause with citations and Unicode-offset continuation. Follow next_offset for an oversized clause; context_clause_ids identify governing clauses still to read; context_clauses labels those IDs with bounded first-line source previews. Read the relevant full child clauses instead of repeating keyword searches. A fragment or unresolved table/context is not a complete requirement. When table_structure_omitted, use table_cell_offset=0 and follow next_cell_offset for all original cells; use separate requests for text offset.',
  'input_schema':schema({'source_sha256':SOURCE,'clause_id':{'type':'string','pattern':'^clause-[a-f0-9]{64}$'},
    'budget':{'type':'integer','minimum':1024,'maximum':12000},'offset':OFFSET,'table_cell_offset':OFFSET},('source_sha256','clause_id')),
  'method':'GET','path':'/api/projects/{project_id}/specifications/clause','kind':'read'},
 {'name':'read_spec_section','description':'Read an ordered, bounded range of original section clauses. This enumerates source evidence rather than top-k search. Follow next_offset; use read_spec_clause for blocked_clause_id. Use section_id=unclassified to review content without a recognized section. External context and review gaps still matter. The first page lists drawing_citations: drawings that print this section number (follow next_tool for all); a citation is not applicability.',
  'input_schema':schema({'source_sha256':SOURCE,'section_id':{'type':'string','pattern':'^(section-[a-f0-9]{64}|unclassified)$'},
    'budget':{'type':'integer','minimum':1024,'maximum':12000},'offset':OFFSET,
    'limit':{'type':'integer','minimum':1,'maximum':40}},('source_sha256','section_id')),
  'method':'GET','path':'/api/projects/{project_id}/specifications/section','kind':'read'},
 {'name':'get_spec_index','description':'List uploaded specification evidence sources, generation identities and coverage. Works across trades without a parsed estimate. Page with next_offset; indexed is not interpretation or scope completeness.',
  'input_schema':schema({'offset':OFFSET,'limit':{'type':'integer','minimum':1,'maximum':40}}),
  'method':'GET','path':'/api/projects/{project_id}/specifications','kind':'read'},
 {'name':'search_specifications','description':'Retrieve bounded, cited specification clauses across trades from an uploaded source. When the user names a section, get its ID with get_spec_sections and pass section_id to avoid unrelated sections consuming evidence. Use separate scoped searches for separate sections. Returns parent conditions/qualifiers and reports omitted context, conflicts and unread coverage. If a family exceeds the budget, read blocked_clause_id with read_spec_clause instead of repeating the same search or guessing section offsets. Never infer absence or completeness from top-k results. Whole specification PDFs are not needed for this lookup.',
  'input_schema':schema({'source_sha256':SOURCE,'q':{'type':'string','minLength':1,'maxLength':1000},
     'budget':{'type':'integer','minimum':1024,'maximum':12000},'offset':{'type':'integer','minimum':0,'maximum':100},
     'limit':{'type':'integer','minimum':1,'maximum':20},
     'section_id':{'type':'string','pattern':'^(section-[a-f0-9]{64}|unclassified)$'},
     'trade':{'type':'string','minLength':1,'maxLength':60,'description':'Search only this trade\'s sections and the sections they point to (e.g. "flooring", "electrical"). Use instead of section_id when the question is about a trade, not one section.'}},('source_sha256','q')),
  'method':'GET','path':'/api/projects/{project_id}/specifications/search','kind':'read'},
 {'name':'get_spec_trades','description':'Which trades the indexed specification books cover: per trade its MasterFormat sections (company trades first), trades the company bids that have no sections, and sections no trade claims. Start here for any trade question about the specs; then get_spec_trade_packet.',
  'input_schema':schema({}),
  'method':'GET','path':'/api/projects/{project_id}/specifications/trades','kind':'read'},
 {'name':'get_spec_trade_packet','description':'Everything the specs say for one trade, organized: its sections across every book with their articles (1.4 SUBMITTALS, 2.2 MATERIALS, 3.3 INSTALLATION...), the other sections they point to, and the Division 01 general requirements that govern every trade. Give topic (scope, submittals, products, quality, installation, delivery, warranty, conditions, performance, closeout, references) to list only those articles, e.g. topic=warranty for every warranty article of the trade plus the Division 01 warranty section. Then read_spec_article for the exact text. Filing is a reading aid, not scope responsibility.',
  'input_schema':schema({'trade':{'type':'string','minLength':1,'maxLength':60},'topic':{'type':'string','enum':['scope', 'submittals', 'products', 'quality', 'installation', 'delivery', 'warranty', 'conditions', 'performance', 'closeout', 'references']},
     'budget':{'type':'integer','minimum':1024,'maximum':12000},'offset':OFFSET},('trade',)),
  'method':'GET','path':'/api/projects/{project_id}/specifications/trade','kind':'read'},
 {'name':'read_spec_article','description':'Read one whole article of a section ("1.4" SUBMITTALS, "2.2" MATERIALS) with every clause under it, cited to pages. The article numbers come from get_spec_trade_packet. Use this instead of paging a whole section when the question is about one topic. Continue with next_offset.',
  'input_schema':schema({'source_sha256':SOURCE,'section_id':{'type':'string','pattern':'^section-[a-f0-9]{64}$'},
     'article':{'type':'string','pattern':'^\\d{1,2}\\.\\d{1,2}$'},'budget':{'type':'integer','minimum':1024,'maximum':12000},'offset':OFFSET},('source_sha256','section_id','article')),
  'method':'GET','path':'/api/projects/{project_id}/specifications/article','kind':'read'},
 {'name':'get_spec_sections','description':'Read the observed specification section inventory for a current source. Use q to filter section numbers/titles instead of paging the whole book for one trade. This filters inventory metadata, not clause text; use search_specifications for exact source passages. Custom formats and unresolved sections remain available; section classification does not assign scope responsibility.',
  'input_schema':schema({'source_sha256':SOURCE,'q':{'type':'string','maxLength':200},'offset':OFFSET,'limit':{'type':'integer','minimum':1,'maximum':80}},('source_sha256',)),
  'method':'GET','path':'/api/projects/{project_id}/specifications/sections','kind':'read'},
 {'name':'get_spec_coverage','description':'Inspect specification page routing, reader failures, OCR/table review needs and source coverage. Follow next_offset for every page; the evidence byte bound can return fewer pages than limit. Successful parsing does not establish semantic or contractual completeness.',
  'input_schema':schema({'source_sha256':SOURCE,'offset':OFFSET,'limit':{'type':'integer','minimum':1,'maximum':80}},('source_sha256',)),
  'method':'GET','path':'/api/projects/{project_id}/specifications/coverage','kind':'read'},
 {'name':'index_specification','description':'Start local OpenDataLoader/Docling specification indexing for one uploaded source when the user requests document reading. Uses durable jobs and no paid provider calls; requires current project editing permission. Does not generate or accept estimate scope.',
  'input_schema':schema({'source_sha256':SOURCE},('source_sha256',)),
  'method':'POST','path':'/api/projects/{project_id}/specifications/index','kind':'write'},
]

# The chat executor uses explicit transport mappings; input schemas alone do
# not forward arguments. MCP uses the same route/query names independently.
for tool in TOOLS:
    properties=tool['input_schema']['properties']
    if tool['method']=='GET':tool['query']={name:name for name in properties if name not in tool.get('path_args',())}
    else:tool['body']=tuple(properties)
