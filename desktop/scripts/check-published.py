"""Disposable hosted runners only. Verify the published update against an isolated previous installation."""
import hashlib, json, os, plistlib, subprocess, sys
from pathlib import Path

assert os.environ.get("GITHUB_ACTIONS") == "true"
platform = sys.argv[1]
tmp = Path(os.environ["RUNNER_TEMP"]) / "upgrade-check"
tmp.mkdir()
home = tmp / "profile"
def run(*cmd):
    subprocess.run(list(map(str,cmd)), check=True,timeout=1200 if str(cmd[0])=="msiexec.exe" else 420)
def old(suffix):
    name = "OpenTakeoff_1.0.54_"+suffix
    dest = tmp/name
    run("curl", "-fsSL", "--retry", "4", "-o", dest, "https://github.com/Kentucky-ai/opentakeoff/releases/download/v1.0.54/"+name)
    with dest.open("rb") as f:
        h=hashlib.sha256()
        for block in iter(lambda:f.read(1024**2),b""):
            h.update(block)
    assert h.hexdigest()==digests[name], name
    print("Verified v1.0.54 SHA256",name,flush=True)
    return dest
def smoke(resources):
    assert (resources/"app/backend/local_server.py").is_file(), resources
    print("Testing installed resources",resources,flush=True)
    if platform.startswith("macos"):
        launcher=resources.parents[1]/"MacOS/otp-launcher"
        if smoke.count==0:
            run("codesign","--verify","--deep","--strict",app)
        else:
            # Compare the DMG as installed, including every regular file and symlink, to the updater.
            # The HFS disk image includes FinderInfo. Assess that original copy with Gatekeeper before launch.
            run("spctl","-a","-t","exec","-vv",app)
            run("syspolicy_check","distribution",app)
            run("codesign","--verify","--deep",app)
            reference=tmp/"reference"
            reference.mkdir()
            run("tar","-xzf",next(Path("dist").glob("*.app.tar.gz")),"-C",reference)
            clean=reference/"OpenTakeoff.app"
            run("codesign","--verify","--deep","--strict",clean)
            run("xcrun","stapler","validate",clean)
            def inventory(tree):
                entries={}
                for path in tree.rglob("*"):
                    key=path.relative_to(tree).as_posix()
                    if path.is_symlink(): entries[key]=("link",os.readlink(path))
                    elif path.is_file(): entries[key]=("file",hashlib.sha256(path.read_bytes()).hexdigest())
                return entries
            before,after=inventory(clean),inventory(app)
            print("Updater and DMG file counts",len(before),len(after),flush=True)
            mismatches=[k for k in set(before)|set(after) if before.get(k)!=after.get(k)]
            assert not mismatches,mismatches[:8]
            print("DMG files and symlinks match the strictly verified updater payload",flush=True)
            # Keep the separate strict check on a clean copy without HFS FinderInfo metadata.
            plain=tmp/"no-finder-metadata.app"
            run("ditto","--norsrc","--noextattr",app,plain)
            run("codesign","--verify","--deep","--strict",plain)
        run("xcrun","stapler","validate",app)
    elif os.name=="nt":
        launcher=resources.parent/"otp-launcher.exe"
    else:
        launcher=(resources.parents[2]/"bin/otp-launcher")
    if not launcher.is_file():
        print("No separate launcher at",launcher,"using this release's test launcher against the installed files")
        run("cargo","build","--locked","--no-default-features","--bin","otp-launcher","--manifest-path","desktop/src-tauri/Cargo.toml")
        launcher=Path("desktop/src-tauri/target/debug")/("otp-launcher.exe" if os.name=="nt" else "otp-launcher")
    assert launcher.is_file(),launcher
    run(launcher,"--smoke","--ephemeral-secrets","--home",home,"--resources",resources)
    marker = home/"workspace"/"upgrade-check.txt"
    if not marker.exists() and not getattr(smoke,"initialized",False):
        marker.write_text("Fictional workspace 1.0.54")
        smoke.initialized=True
    assert marker.read_text()=="Fictional workspace 1.0.54"
    mcp=json.loads((resources/"mcp-server/package.json").read_text())["version"]
    print("Bundled MCP",mcp,flush=True)
    assert mcp==("1.0.0" if smoke.count==0 else "1.0.2")
    smoke.count+=1
smoke.count=0
digests = {'OpenTakeoff_1.0.54_aarch64.app.tar.gz': '2625e3ad1dc83e6a5702b69c7c87555272853b36a5a2283adcd64b5cba1852d0', 'OpenTakeoff_1.0.54_amd64.deb': '3835b15702a8ab22b3b9dceb27e72596da7dcc9d16501b0a358c5d2ebd6fc622', 'OpenTakeoff_1.0.54_x64-setup.exe': 'cee4b9d25cdfe58903e480f2170a1401786ea0def33b9f0f4a050198e428fefc', 'OpenTakeoff_1.0.54_x64_en-US.msi': '8ed67dde69ecf52c8ac99028b3029387860e67ae2f3c8bac20c94ba513055631', 'OpenTakeoff_1.0.54_x86_64.app.tar.gz': '7479c2d9c641b97c752269314c86a91bb4a26b42206ef0def12786bf7dde3e9c'}
if platform.startswith("macos"):
    arch=platform.split("-",1)[1]
    app=tmp/"OpenTakeoff.app"
    run("tar","-xzf",old(arch+".app.tar.gz"),"-C",tmp)
    def check_mac(version):
        plist=plistlib.loads((app/"Contents/Info.plist").read_bytes())
        assert plist["CFBundleShortVersionString"]==version,plist["CFBundleShortVersionString"]
        run("lipo",app/"Contents/MacOS/opentakeoff","-verify_arch","arm64" if arch=="aarch64" else arch)
        smoke(app/"Contents/Resources/resources")
    check_mac("1.0.54")
    dmg=next(Path("dist").glob("*.dmg"))
    run("hdiutil","verify",dmg)
    mount=tmp/"disk"
    run("hdiutil","attach","-nobrowse","-readonly","-mountpoint",mount,dmg)
    app.rename(tmp/"previous.app")
    run("ditto",mount/"OpenTakeoff.app",app)
    check_mac(os.environ["VERSION"])
elif platform.startswith("windows"):
    if platform.endswith("msi"):
        for package in [old("x64_en-US.msi"),next(Path("dist").glob("*.msi"))]:
            run("msiexec.exe","/i",package.resolve(),"/qn","/norestart")
            candidates=[p/"OpenTakeoff"/"resources" for p in map(Path,[os.environ["ProgramFiles"],os.environ["LOCALAPPDATA"],os.environ["ProgramFiles(x86)"]])]
            smoke(next(p for p in candidates if p.is_dir()))
    else:
        folder=tmp/"installed"
        for package in [old("x64-setup.exe"),next(Path("dist").glob("*-setup.exe"))]:
            run(package.resolve(),"/S","/D="+str(folder))
            smoke(folder/"resources")
else:
    for package in [old("amd64.deb"),next(Path("dist").glob("*.deb"))]:
        run("sudo","apt-get","install","-y",package.resolve())
        name=subprocess.check_output(["dpkg-deb","-f",package,"Package"],text=True).strip()
        paths=subprocess.check_output(["dpkg","-L",name],text=True).splitlines()
        print("Installed package",name,[p for p in paths if p.endswith("backend/local_server.py")])
        smoke(next(Path(p).parents[2] for p in paths if p.endswith("/resources/app/backend/local_server.py")))
    image=next(Path("dist").glob("*.AppImage"))
    image.chmod(0o755)
    subprocess.run([image.resolve(),"--appimage-extract"],stdout=subprocess.DEVNULL,check=True)
    smoke(next(Path("squashfs-root").rglob("resources/app/backend/local_server.py")).parents[2])
print("Published upgrade passed",platform,flush=True)
