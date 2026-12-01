"""Conservative observed section/list structure, retaining all source text."""
from __future__ import annotations

from collections import defaultdict
import re

from .contracts import Clause,Section,Reference,digest

SECTION=re.compile(r"^\s*(?:SECTION|DOCUMENT)\s+(\d{2}[ -]?\d{2}[ -]?\d{2}(?:[.]\d{2})?|\d{5})\s*(?:[-–—:]\s*)?(.*)$",re.I)
# A heading printed as the bare number, a dash and an upper-case title ("05 21 00 - STEEL JOIST FRAMING",
# "00 21 13 - INSTRUCTIONS TO BIDDERS"; public manuals 2026-10-23). The dash keeps contents lines
# ("00 21 13 INSTRUCTIONS TO BIDDERS") and page footers ("05 21 00 - 1") out.
BARE_SECTION=re.compile(r"^\s*(\d{2} \d{2} \d{2}(?:[.]\d{2})?)\s*[-–—]\s*([^a-z]*[A-Z][^a-z]*)$")
PART=re.compile(r"^\s*PART\s+([123])\s*[-–—:]?\s*(.*)$",re.I)
ARTICLE=re.compile(r"^\s*(\d{1,2}[.]\d{1,2})\s+(.+)$")
LIST=re.compile(r"^\s*([A-Z]|\d{1,2}|[a-z])[.)]\s+(.+)$")
FOOTER=re.compile(r"\bSECTION\s+(\d{2}[ -]?\d{2}[ -]?\d{2}(?:[.]\d{2})?|\d{5})\s*[-–—]\s*Page\s+\d+",re.I)
SECTION_REFERENCE=re.compile(r'\bSECTION\s+(\d{2}[ -]?\d{2}[ -]?\d{2}(?:[.]\d{2})?|\d{5})\b',re.I)
# The printed close of a section or front-end document. What follows it until the next heading (exhibits, appended
# reports, forms; SET04-03 pages 837-877 after 26 51 19) is not that section's text.
END_MARK=re.compile(r"^\s*END\s+OF\s+(?:SECTION|DOCUMENT)\b(?:\s+(\d{2}[ -]?\d{2}[ -]?\d{2}(?:[.]\d{2})?|\d{5}))?[\s.]*$",re.I)
STANDARD_REFERENCE=re.compile(r'\b(ASTM|ANSI|NFPA|UL|ISO|ACI|AISC|AWS|ASME|ASHRAE|IEEE|AWWA)\s+([A-Z]{0,3}\s?\d(?:[A-Z0-9./-]*[A-Z0-9])?)',re.I)


def section_number(value):
    compact=re.sub(r"[ -]","",value)
    return ' '.join((compact[:2],compact[2:4],compact[4:])) if len(compact)>=6 else compact


def section_title(match, lines):
    """Read wrapped title lines from the observed heading, never body prose."""
    title=match.group(2).strip()
    for line in lines[1:]:
        line=line.strip()
        if not line:continue
        if (not line.isupper() or SECTION.match(line) or PART.match(line)
                or ARTICLE.match(line) or LIST.match(line) or line=='END OF SECTION'
                or len(title)+len(line)>200):break
        title=' '.join(filter(None,(title,line)))
    return title or section_number(match.group(1))


def build(generation):
    pages=defaultdict(list)
    for block in generation.blocks:pages[block.citations[0].page_ordinal].append(block)
    sections=[];clauses=[];current=None;part=None;article=None;article_clause=None;list_parents={};last_page=None
    closed=None;closed_page=None
    section_blocks=defaultdict(list)
    previous_body=None
    for ordinal in sorted(pages):
        rows=sorted(pages[ordinal],key=lambda b:(b.order,b.citations[0].bbox.coordinates[1]))
        footers={section_number(m.group(1)) for b in rows if (m:=FOOTER.search(b.text_raw))}
        # A changed printed footer is strong section-boundary evidence, but an
        # ambiguous footer is never used to assign all text to one guessed section.
        if len(footers)==1 and current and current.number not in footers:
            current=None;part=None;article=None;article_clause=None;list_parents={}
        if last_page is not None and ordinal!=last_page+1:
            # Sparse reads cannot silently infer missing-page continuations.
            current=None;part=None;article=None;article_clause=None;list_parents={}
        for block in rows:
            text=block.text_raw.strip()
            if block.content_layer=='furniture':
                # Parser labels are observations, not authority to discard a
                # clause. Preserve potentially meaningful headers/footers in
                # search and exhaustive reads without letting their numbering
                # reset body hierarchy.
                # The header/footer of the page a section closes on is still that section's page furniture.
                owner=current or (closed if closed and closed_page==ordinal else None)
                clause=Clause(id='clause-'+digest({'generation':generation.id,'block':block.id}),
                    section_id=owner.id if owner else None,path=('Source furniture',),
                    text_raw=block.text_raw,block_ids=(block.id,),
                    quality_flags=tuple(dict.fromkeys((*block.quality_flags,'furniture_classification_unverified'))))
                clauses.append(clause)
                if owner:section_blocks[owner.id].append(block.id)
                continue
            lines=text.splitlines()
            first=lines[0] if lines else ''
            m=SECTION.match(first) or BARE_SECTION.match(first)
            # Related-requirement paragraphs often start `Section 079200
            # "Joint Sealants" for ...`. That is a literal reference, not a
            # new section heading, and must not relabel subsequent pages.
            if (m and m.group(2).lstrip().startswith(('"', "'", '“', '‘'))
                    and not first[:m.start(2)].rstrip().endswith(('-', '–', '—', ':'))):
                m=None
            if m and len(first)<200:
                number=section_number(m.group(1))
                # Repeated section labels stay source-owned, not new logical sections.
                if not current or current.number!=number:
                    current=Section(id='section-'+digest({'generation':generation.id,'first_block':block.id}),
                        number=number,title=section_title(m,lines),block_ids=(block.id,),boundary_status='observed')
                    sections.append(current);part=None;article=None;article_clause=None;list_parents={}
                section_blocks[current.id].append(block.id)
            if current is None and len(footers)==1:
                number=next(iter(footers))
                if closed and closed.number==number:
                    # Pages after END OF SECTION that still print its footer are its own attachments, not a
                    # second section with the same number.
                    current=closed
                else:
                    current=Section(id='section-'+digest({'generation':generation.id,'page':ordinal,'number':number}),
                        number=number,title=number,block_ids=(block.id,),boundary_status='inferred')
                    sections.append(current)
            if m:closed=None
            if current:section_blocks[current.id].append(block.id)
            path=[];parent=None;flags=list(block.quality_flags)
            if match:=PART.match(first):
                part='PART '+match.group(1);article=None;article_clause=None;list_parents={}
            if part:path.append(part)
            is_article=bool(ARTICLE.match(first))
            if match:=ARTICLE.match(first):
                article=match.group(1);article_clause=None;list_parents={}
            if article:path.append(article)
            if match:=LIST.match(first):
                marker=match.group(1)
                level=1 if marker.isupper() else 2 if marker.isdigit() else 3
                parent=list_parents.get(level-1) or article_clause
                path.append(marker)
                list_parents={k:v for k,v in list_parents.items() if k<level}
            else:
                level=None
                if not is_article and not m and not PART.match(first):parent=article_clause
                # Native PDF readers sometimes split a wrapped sentence into
                # adjacent paragraph blocks. Retain both literal observations
                # and expose the continuation as governing context, rather
                # than orphaning a temperature/exception below its list item.
                if (previous_body and first[:1].islower() and not is_article
                        and not m and not PART.match(first) and not block.table_cells):
                    prior,prior_clause=previous_body
                    a=prior.citations[0];b=block.citations[0]
                    x0,y0,x1,y1=a.bbox.coordinates;u0,v0,u1,v1=b.bbox.coordinates
                    if (a.page_ordinal==ordinal and a.reader==b.reader and not prior.table_cells
                            and prior_clause.section_id==(current.id if current else None)
                            and prior_clause.path[:len(path)]==tuple(path)
                            and prior_clause.text_raw.rstrip()[-1:] not in '.!?;:'
                            and x0-.002<=u0<=min(x1,x0+.1) and u1<=x1+.02
                            and 0<=v0-y1<=min(.004,(y1-y0)*.6)):
                        parent=prior_clause.id
                        flags.append('spatial_continuation_unverified')
            if current is None:flags.append('section_unresolved')
            elif current.boundary_status=='inferred':flags.append('section_boundary_inferred')
            if current is None and closed:
                flags.append('after_end_of_section');path.insert(0,'After END OF SECTION '+(closed.number or closed.title))
            if block.conflicting_block_ids:flags.append('reader_disagreement')
            if not m and not PART.match(first) and not ARTICLE.match(first) and not LIST.match(first):
                flags.append('clause_boundary_unverified')
            clause=Clause(id='clause-'+digest({'generation':generation.id,'block':block.id}),
                section_id=current.id if current else None,path=tuple(path),text_raw=block.text_raw,
                block_ids=(block.id,),parent_id=parent,quality_flags=tuple(dict.fromkeys(flags)))
            clauses.append(clause)
            previous_body=(block,clause)
            if is_article:article_clause=clause.id
            if level:list_parents[level]=clause.id
            if current and END_MARK.match(first) and len(lines)==1:
                closed=current;closed_page=ordinal;current=None;part=None;article=None;article_clause=None;list_parents={}
        last_page=ordinal
    sections=[s.model_copy(update={'block_ids':tuple(dict.fromkeys(section_blocks[s.id]))}) for s in sections]
    # Literal cross-section references, not inferred contractual applicability.
    numbers=defaultdict(list)
    for section in sections:
        if section.number:numbers[re.sub(r'\s','',section.number)].append(section.id)
    by_section=defaultdict(list)
    for clause in clauses:by_section[clause.section_id].append(clause.id)
    linked=[]
    for clause in clauses:
        related=[];references=[]
        for match in SECTION_REFERENCE.finditer(clause.text_raw):
            targets=numbers.get(re.sub(r'[ -]','',match.group(1)),[])
            references.append(Reference(kind='section',text_raw=match.group(),identifier=section_number(match.group(1)),
                start_offset=match.start(),end_offset=match.end(),target_section_ids=tuple(targets),
                status='resolved_in_source' if len(targets)==1 else 'ambiguous_in_source' if targets else 'unresolved_in_source'))
            if len(targets)==1 and targets[0]!=clause.section_id:
                # Link a section's intro only; retrieval can expand its remaining clauses explicitly.
                related.extend(by_section[targets[0]][:1])
        for match in STANDARD_REFERENCE.finditer(clause.text_raw):
            references.append(Reference(kind='standard',text_raw=match.group(),
                identifier=match.group(1).upper()+' '+re.sub(r'\s','',match.group(2)).upper(),
                start_offset=match.start(),end_offset=match.end(),status='external'))
        linked.append(clause.model_copy(update={'related_clause_ids':tuple(dict.fromkeys(related)),
            'references':tuple(references)}))
    result={**generation.model_dump(), 'sections':[s.model_dump() for s in sections],
            'clauses':[c.model_dump() for c in linked]}
    return type(generation).model_validate(result)
