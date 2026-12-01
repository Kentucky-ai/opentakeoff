"""Compile our native-font fix into the pinned reader; never patch an unknown JAR."""
from pathlib import Path
import argparse
import hashlib
import json
import subprocess
import tempfile
import zipfile

BASE_SHA256 = '48ed84b5bf28e6ba82b8f37771fa5604b1f864bf529543910c8825a68965210c'
CLASS = 'org/verapdf/pd/font/truetype/TrueTypeFontProgram.class'
PATCH = 'mac-roman-cmap-v1'


def build(jar, compiler=None):
    jar = Path(jar)
    source = Path(__file__).with_name('TrueTypeFontProgram.java')
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    receipt = jar.with_name('otp-native-font-patch.json')
    base_hash = hashlib.sha256(jar.read_bytes()).hexdigest()
    if receipt.exists():
        prior = json.loads(receipt.read_text())
        if prior.get('source_sha256') == source_hash and prior.get('jar_sha256') == base_hash:
            return prior
    if base_hash != BASE_SHA256:
        raise ValueError('Unknown OpenDataLoader JAR; review and rebase the native-font patch')
    # Stage beside the destination so replacement stays atomic across mounts.
    with tempfile.TemporaryDirectory(dir=jar.parent) as temporary:
        out = Path(temporary)
        command = (['java', '-jar', str(compiler), '-11', '-proc:none'] if compiler else
                   ['javac', '--release', '11', '-proc:none'])
        subprocess.run([*command, '-classpath', str(jar), '-d', str(out), str(source)], check=True)
        replacement = (out / CLASS).read_bytes()
        rebuilt = out / 'reader.jar'
        with zipfile.ZipFile(jar) as original, zipfile.ZipFile(rebuilt, 'w') as patched:
            if original.namelist().count(CLASS) != 1:
                raise ValueError('Reader class missing or duplicated')
            for entry in original.infolist():
                patched.writestr(entry, replacement if entry.filename == CLASS else original.read(entry))
        rebuilt.replace(jar)
    result = dict(patch=PATCH, base_sha256=BASE_SHA256, source_sha256=source_hash,
                  jar_sha256=hashlib.sha256(jar.read_bytes()).hexdigest())
    receipt.write_text(json.dumps(result, sort_keys=True) + '\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('jar', type=Path)
    parser.add_argument('--compiler', type=Path, help='Optional pinned Eclipse compiler JAR for local checks')
    args = parser.parse_args()
    print(json.dumps(build(args.jar, args.compiler), sort_keys=True))
