"""Optional paid training. Use an empty target folder and a CUDA environment."""
from pathlib import Path
import os,json,sys,subprocess
root=Path(__file__).resolve().parents[1]
def main(dest):
    dest.mkdir(exist_ok=False,parents=True)
    base=Path(os.environ['VBA']).resolve()
    for name,parent in [('rank','rank'),('action','universal')]:
        wd=dest/name
        wd.mkdir()
        for src,target in [(base/'tokenizer.json','tokenizer.json'),(base/'model.safetensors','bge.safetensors'),(root/'model'/(parent+'.f16'),'initial.f16')]:
            (wd/target).symlink_to(src)
        for suffix in ['.json','.spec.json']:
            (wd/(name+suffix)).symlink_to(root/'run'/(name+suffix))
        subprocess.run([sys.executable,'-IB',str(root/'src/train.py'),name],cwd=wd,check=True)
if __name__=='__main__':
    if len(sys.argv)!=3 or sys.argv[1]!='--gpu-fit':raise SystemExit('Pass --gpu-fit and a NEW target folder.')
    main(Path(sys.argv[2]))
