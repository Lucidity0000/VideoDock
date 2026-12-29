# PyInstaller spec for the windowed Windows application.
import argparse
import re
import tomllib
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('--portable', action='store_true')
parser.add_argument('--app-icon')
options = parser.parse_args()
root = Path(SPECPATH).parent
version = tomllib.loads((root / 'pyproject.toml').read_text(encoding='utf-8'))['project']['version']
vendor = root / 'vendor'
entries = [str(root / 'run_videodock.py')]
tools = ['yt-dlp.exe', 'ffmpeg.exe', 'ffprobe.exe', 'deno.exe']
if options.portable:
    entries.append(str(root / 'run_videodock_cli.py'))
else:
    tools.append('VideoDockWorker.exe')
a = Analysis(
    entries,
    pathex=[str(root)],
    binaries=[(str(vendor / name), 'vendor') for name in tools],
    datas=[(str(root / 'THIRD_PARTY_NOTICES.md'), '.'), (str(vendor / 'ffmpeg-LICENSE'), 'vendor'),
           *((str(root / name), '.') for name in ('LICENSE', 'CREDITS.md', 'CITATION.cff', 'DISTRIBUTION.md')),
           (str(root / 'README.md'), '.'), (str(root / 'RELEASE_VALIDATION.md'), '.'),
           (str(root / 'CHANGELOG.md'), '.'),
           *((str(root / 'docs' / name), 'docs')
             for name in ('guide.md', 'captions.md', 'development.md', 'downloads.png')),
           (str(root / 'requirements-inference.lock.txt'), '.'),
           (str(root / 'packaging' / 'inference-runtime.lock.json'), '.'),
           (str(root / 'videodock' / 'model_catalog.json'), 'videodock'),
           (str(root / 'videodock' / 'assets'), 'videodock/assets'),
           (str(root / 'videodock' / 'locales'), 'videodock/locales')],
    hiddenimports=[], hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=['yt_dlp', 'faster_whisper', 'ctranslate2', 'onnxruntime', 'av', 'tokenizers', 'sentencepiece', 'opencc', 'torch', 'transformers', 'transcribe_cpp'], noarchive=False, optimize=0,
)
# Qt 6.11 uses the ICU API supplied by Windows. An unrelated ICU from another
# program on the build machine's PATH can be picked up by dependency scanning,
# shadow the system library, and make QtCore fail with a missing entry point.
a.binaries = [entry for entry in a.binaries
              if not re.fullmatch(r'icu(?:uc|in|dt)\d*\.dll', Path(entry[0]).name.lower())]
if options.portable:
    # No PDF viewer or QML virtual keyboard. Those plugins bring in an
    # otherwise unused QML, Quick, PDF and software OpenGL runtime.
    unused = {'qtvirtualkeyboardplugin.dll', 'qpdf.dll', 'qt6pdf.dll', 'qt6virtualkeyboard.dll',
              'qt6quick.dll', 'qt6qml.dll', 'qt6qmlmeta.dll', 'qt6qmlmodels.dll',
              'qt6qmlworkerscript.dll', 'qt6opengl.dll', 'opengl32sw.dll'}
    a.binaries = [entry for entry in a.binaries if Path(entry[0]).name.lower() not in unused]

pyz = PYZ(a.pure)
# PyInstaller puts the common runtime hooks before the entry scripts.
hooks = a.scripts[:-len(entries)]


def application(index, name, console):
    script = a.scripts[len(hooks) + index]
    assert Path(script[1]).resolve() == Path(entries[index]).resolve()
    return EXE(pyz, [*hooks, script], [], exclude_binaries=True, name=name, icon=options.app_icon,
               debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
               console=console, disable_windowed_traceback=False)


executables = [application(0, 'VideoDock', False)]
if options.portable:
    executables.append(application(1, 'videodock-cli', True))
runtime_datas = [] if options.portable else [
                 ('vendor/' + name + '/' + path.relative_to(vendor / name).as_posix(), str(path), 'DATA')
                 for name in ('inference', 'llama', 'cuda12')
                 for path in (vendor / name).rglob('*') if path.is_file()]
coll = COLLECT(*executables, a.binaries, a.datas, runtime_datas,
               strip=False, upx=False, name=f'VideoDock-{version}')

