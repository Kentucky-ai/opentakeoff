"""Canvas commits may record an identity, never launder old/mixed source evidence."""
import hashlib
import pytest
from canvas_source_inputs import missing_inputs
from modules.estimator_guide.model import WorksheetModel, SourceInput
from modules.estimator_guide.scope_adapter import evidence


@pytest.mark.parametrize('fault', ['none','pending','wrong_claim','unhashable_claim','wrong_manifest','mixed','existing_old','unsafe'])
def test_recorded_canvas_inputs_require_current_consistent_accepted_file_evidence(tmp_path, fault):
    content=b'fictional source identity fixture'
    (tmp_path/'plan.pdf').write_bytes(content)
    sha=hashlib.sha256(content).hexdigest()
    old='0'*64
    model=WorksheetModel(project_id='p')
    name='../plan.pdf' if fault=='unsafe' else 'plan.pdf'
    origin={'source_hash':old if fault=='wrong_claim' else sha,'reviewed':fault!='pending'}
    if fault=='unhashable_claim':origin['source_hash']=[sha]
    ann={'shapes':[{'sheet_id':name+'#6','origin':origin}]}
    if fault=='mixed':ann['shapes'].append({'sheet_id':name+'#6'})
    if fault=='existing_old':model.source_inputs=[SourceInput(path='plan.pdf',sha256=old)]
    record={'source_files':[{'name':name,'sha256':old if fault=='wrong_manifest' else sha,'kind':'plan'}]}
    added=missing_inputs(model,ann,record,tmp_path)
    assert bool(added)==(fault=='none')
    if added:
        model.source_inputs.extend(added)
        ref=evidence('canvas','shape','plan.pdf','',6,'',model,record)
        assert ref.lineage=='recorded' and ref.recorded_sha256==sha
        assert ref.verified is False, 'an identity record never certifies quantities or interpretation'
    if fault=='existing_old':assert model.source_inputs[0].sha256==old
