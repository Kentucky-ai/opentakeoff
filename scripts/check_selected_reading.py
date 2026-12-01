#!/usr/bin/env python3
"""Reproduce a local, native-index-only selected PDF input receipt. No AI or meter."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plans', type=Path, required=True)
    parser.add_argument('--specs', type=Path, required=True)
    parser.add_argument('--sheets', nargs='+', default=['A-102', 'A-401', 'A-601'])
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    # This receipt deliberately exercises the native index, not advanced-reader
    # parity or hosted usage. Never connect an operator's persistent workspace.
    for setting in ('OTP_READ_VECTORGRID', 'OTP_READ_OCR', 'OTP_READ_INK', 'OTP_READ_VISIBLE',
                    'OTP_READ_DWG', 'OTP_ROOMS_ENGINE', 'OTP_LINEAR_ENGINE', 'OTP_SYMBOL_LEGEND'):
        os.environ[setting] = 'off'
    os.environ['OTP_COLLAB_STORE'] = 'files'
    os.environ['OTP_PDF_ENGINE'] = 'pdfium'
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'backend'))
    with tempfile.TemporaryDirectory(prefix='otp-selected-read-') as directory:
        os.environ['SPLINE_WORKSPACE'] = directory
        import config
        import document_reading
        import general_reader
        import plan_index
        import store
        import suites
        from modules.estimator_guide import pipeline
        config.WORKSPACE_DIR = Path(directory)
        store.PROJECTS_DIR = Path(directory) / 'projects'
        project_id = store.create_project('Fictional selected-page validation')['id']
        sources = []
        for input_path, name, role in ((args.plans, 'plans.pdf', 'drawing'),
                                       (args.specs, 'specs.pdf', 'specification')):
            data = input_path.read_bytes()
            (store.PROJECTS_DIR / project_id / 'source' / name).write_bytes(data)
            sources.append({'name': name, 'kind': 'plan' if role == 'drawing' else 'spec',
                'document_role': role, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
        store.update_project(project_id, source_files=[sources[0]], work_packages=[
            {'id': 'general', 'label': 'General', 'trade': 'general'}], active_work_package_id='general')
        suites.set_enabled(set())
        plan_index.build(project_id)
        store.update_project(project_id, source_files=sources)
        labels = plan_index.sheet_numbers(store.PROJECTS_DIR / project_id, sources[0]['sha256'])
        wanted = set(args.sheets)
        selected = [plan_index.sheet_key('plans.pdf', page) for page, label in labels.items() if label in wanted]
        if len(selected) != len(wanted) or not wanted <= set(labels.values()):
            raise RuntimeError('The index did not resolve every requested sheet uniquely')
        binding = document_reading.capture(project_id, selected)
        with document_reading.bound(project_id, binding):
            batches = pipeline._batch_pdfs(pipeline._expand_oversized(pipeline._source_pdfs(project_id)))
            estimates = [document_reading.prompt_tokens(pipeline._doc_blocks(batch), '',
                general_reader.SYSTEM, [general_reader.TOOL]) for batch in batches]
            assert all(value <= document_reading.MAX_PROMPT_TOKENS for value in estimates)
            assert sum(source['pages'] for batch in batches for source in batch) == len(selected)
            result = {'source_sha256': sources[0]['sha256'], 'spec_sha256': sources[1]['sha256'],
                'source_pages': pipeline._pdf_page_count(args.plans, sources[0]['sha256']),
                'chosen': binding['sheets'], 'prepared_pages': len(selected),
                'page_maps': [source['model_page_map'] for batch in batches for source in batch],
                'prompt_token_estimates': estimates, 'index_status': plan_index.state(store.PROJECTS_DIR / project_id).get('state'),
                'index_mode': 'native index; advanced readers off', 'pdf_engine': 'pdfium', 'model_calls': 0,
                'meter_calls': 0, 'live_cost_usd': None, 'sheet_labels': args.sheets}
        output = json.dumps(result, indent=2) + '\n'
        if args.output:
            args.output.write_text(output)
        print(output, end='')


if __name__ == '__main__':
    main()
