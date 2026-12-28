#!/usr/bin/env python3
import json, os, sys, time, subprocess
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import round6_lib as L

def main():
    project = Path(sys.argv[1]); mode = sys.argv[2]; label = sys.argv[3]
    root = project.resolve(); out = Path('/root/out')
    info = {'label': label, 'mode': mode, 'project': str(root),
            'machine': (out / 'machine.txt').read_text(errors='replace') if (out / 'machine.txt').exists() else '',
            'config': L.jload(root / '.nift' / 'config.json') if (root / '.nift' / 'config.json').exists() else None,
            'prepare_meta': L.jload(root / 'generated' / 'prepare-meta.json') if (root / 'generated' / 'prepare-meta.json').exists() else None,
            'sitemap_report': L.jload(root / 'generated' / 'sitemap-report.json') if (root / 'generated' / 'sitemap-report.json').exists() else None,
            'sizes': L.meta_sizes(root),
            'df': subprocess.run(['df','-h','/'], text=True, capture_output=True).stdout,
            'df_inodes': subprocess.run(['df','-i','/'], text=True, capture_output=True).stdout}
    # public file count/size (walk may take seconds on 7.2M)
    n = b = 0
    for dp, dns, fns in os.walk(root / 'public'):
        for fn in fns:
            try:
                st = os.stat(os.path.join(dp, fn)); n += 1; b += st.st_size
            except OSError: pass
    info['public'] = {'files': n, 'bytes': b}
    gen_n = gen_b = 0
    for dp, dns, fns in os.walk(root / 'generated'):
        for fn in fns:
            try:
                st = os.stat(os.path.join(dp, fn)); gen_n += 1; gen_b += st.st_size
            except OSError: pass
    info['generated'] = {'files': gen_n, 'bytes': gen_b}
    info['captured'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    L.jsave(out / f'{label}_project_info.json', info)
    print(json.dumps({'label': label, 'public': info['public'], 'generated': info['generated'], 'sizes': info['sizes']}, indent=2))

if __name__ == '__main__': main()
