"""Apply the reviewed legacy SQL delta to its exact retained baseline."""
import argparse,hashlib,json,shutil
from pathlib import Path,PurePosixPath
PACKAGE=Path(__file__).resolve().parent
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def tree(root):return {p.relative_to(root).as_posix():sha(p)for p in root.rglob('*')if p.is_file()}
def digest(values):return hashlib.sha256(json.dumps(sorted(values.items()),separators=(',',':')).encode()).hexdigest()
def apply(source,output,package=PACKAGE):
    source=Path(source).resolve(strict=True);output=Path(output).resolve();package=Path(package).resolve(strict=True)
    if output.exists()or source==output or output.is_relative_to(source)or source.is_relative_to(output):raise ValueError('Use a new separate output directory')
    if any(p.is_symlink()for p in source.rglob('*')):raise ValueError('Symlink baseline not reviewed')
    manifest=json.loads((package/'patch.json').read_text());before=tree(source)
    if len(before)!=716 or digest(before)!=manifest['baseTreeSHA256']:raise ValueError('Baseline does not match the approved legacy F16 module tree')
    entries={**manifest['changed'],**manifest['added']}
    if len(manifest['changed'])!=9 or len(manifest['added'])!=13 or len(entries)!=22:raise ValueError('Unexpected patch scope')
    for name,expected in entries.items():
        relative=PurePosixPath(name)
        if relative.is_absolute()or'..'in relative.parts or'\\'in name or':'in name or relative.suffix not in('.py','.sql'):raise ValueError('Invalid module path')
        file=package/'modules'/name
        if not file.resolve(strict=True).is_relative_to((package/'modules').resolve())or file.is_symlink()or sha(file)!=expected:raise ValueError('Packaged module changed: '+name)
        if(name in before)!=(name in manifest['changed']):raise ValueError('Unexpected module existence: '+name)
    shutil.copytree(source,output)
    for name in entries:
        dest=output/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(package/'modules'/name,dest)
    after=tree(output)
    if len(after)!=729 or digest(after)!=manifest['candidateTreeSHA256']:raise ValueError('Reconstructed candidate does not match the reviewed source')
    if any(after[name]!=value for name,value in before.items()if name not in manifest['changed']):raise ValueError('Protected baseline module changed')
    return {'reproduced':True,'modules':729,'changed':9,'added':13,'protected':707,'candidateTreeSHA256':digest(after),'liveChanged':False}
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--source',required=True);parser.add_argument('--output',required=True);args=parser.parse_args()
    print(json.dumps(apply(args.source,args.output)))
