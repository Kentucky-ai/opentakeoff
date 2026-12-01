#!/usr/bin/env python3
"""Fetch the specification retrieval models at pinned revisions and verify every file's SHA-256.

Run once at image build. A changed, missing or substituted file fails the build; nothing is fetched at run time.
  embed  — BAAI/bge-small-en-v1.5 (MIT), the dense lane of hybrid search
  rerank — cross-encoder/ms-marco-MiniLM-L6-v2 (Apache-2.0), the cross-encoder over the fused top 40

Both ship as their publishers' own ONNX exports at the same revisions: onnxruntime runs them 1.6-1.8x faster than
eager torch on CPU with the same vectors and scores (judged rankings identical on 36 questions). The int8 variants
were faster still but lost ranking quality on 94 judged questions (docs/DRAWING_SPEC_CROSSREFS.md), so they are not used.
"""
from pathlib import Path
import hashlib, sys, urllib.request

MODELS = {
    'embed': ('BAAI/bge-small-en-v1.5', '5c38ec7c405ec4b44b94cc5a9bb96e735b38267a', {
        '1_Pooling/config.json': 'd1caf60c96f5fba2157c0c26b76d80818fad6cf0b8eb5e73ec372ff9818eba5c',
        'config.json': '094f8e891b932f2000c92cfc663bac4c62069f5d8af5b5278c4306aef3084750',
        'modules.json': '84e40c8e006c9b1d6c122e02cba9b02458120b5fb0c87b746c41e0207cf642cf',
        'sentence_bert_config.json': '84e39fda68ccbff05bfa723ae9c0e70e23e2ec373b76e0f8c6e71af72a693cbf',
        'special_tokens_map.json': 'b6d346be366a7d1d48332dbc9fdf3bf8960b5d879522b7799ddba59e76237ee3',
        'tokenizer.json': 'd241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66',
        'tokenizer_config.json': '9261e7d79b44c8195c1cada2b453e55b00aeb81e907a6664974b4d7776172ab3',
        'vocab.txt': '07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3',
        'onnx/model.onnx': '828e1496d7fabb79cfa4dcd84fa38625c0d3d21da474a00f08db0f559940cf35'}),
    'rerank': ('cross-encoder/ms-marco-MiniLM-L6-v2', '233902d25c440f23af6f7d6e94d2946bac0bee0a', {
        'config.json': '380e02c93f431831be65d99a4e7e5f67c133985bf2e77d9d4eba46847190bacc',
        'special_tokens_map.json': '3c3507f36dff57bce437223db3b3081d1e2b52ec3e56ee55438193ecb2c94dd6',
        'tokenizer.json': 'd241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66',
        'tokenizer_config.json': 'a5c2e5a7b1a29a0702cd28c08a399b5ecc110c263009d17f7e3b415f25905fd8',
        'vocab.txt': '07eced375cec144d27c900241f3e339478dec958f92fddbc551f295c992038a3',
        'onnx/model.onnx': '5d3e70fd0c9ff14b9b5169a51e957b7a9c74897afd0a35ce4bd318150c1d4d4a'}),
}


def main(root):
    root = Path(root)
    for name, (repo, revision, files) in MODELS.items():
        for path, expected in files.items():
            target = root / name / path
            target.parent.mkdir(parents=True, exist_ok=True)
            url = f'https://huggingface.co/{repo}/resolve/{revision}/{path}'
            with urllib.request.urlopen(url, timeout=120) as response:
                data = response.read()
            actual = hashlib.sha256(data).hexdigest()
            if actual != expected:
                sys.exit(f'{repo}@{revision} {path}: sha256 {actual} != {expected}')
            target.write_bytes(data)
        print(f'{name}: {repo}@{revision} ({len(files)} files verified)')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else '/opt/otp/spec-models/retrieval')
