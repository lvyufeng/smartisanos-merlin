#!/usr/bin/env python3
import os, re, stat, sys

KEY = 'ro.apex.updatable'
APEXES = ('com.android.runtime', 'com.android.adbd', 'com.android.art.release')

def configure(text: str) -> str:
    out, values = [], set()
    for line in re.split(r'(?<=\n)|(?<=\r)(?!\n)', text):
        eol = '\r\n' if line.endswith('\r\n') else line[-1] if line.endswith(('\n', '\r')) else ''
        body = line[:-len(eol)] if eol else line
        m = re.match(r'^([ \t\ufeff]*ro\.apex\.updatable[ \t]*=[ \t]*)(.*?)([ \t]*)$', body)
        if m:
            val = m.group(2)
            if val not in ('true', 'false'): raise ValueError(f'invalid {KEY} value: {val!r}')
            values.add(val)
            body = m.group(1) + ('false' if val == 'true' else val) + m.group(3)
        elif re.match(r'^[ \t\ufeff]*ro\.apex\.updatable(?:[ \t]|$)', body):
            raise ValueError(f'malformed {KEY} line')
        out.append(body + eol)
    if len(values) > 1: raise ValueError(f'conflicting {KEY} values')
    if values: return ''.join(out)
    sep = '' if not text or text.endswith(('\n', '\r')) else '\n'
    return text + sep + KEY + '=false\n'

def _readonly(path):
    path = os.path.realpath(path)
    ro = bool(os.statvfs(path).f_flag & getattr(os, 'ST_RDONLY', 1))
    best, mro = -1, None
    try:
        with open('/proc/self/mountinfo') as f:
            for line in f:
                fld = line.rstrip('\n').split(' - ', 1)[0].split()
                mp = re.sub(r'\\([0-7]{3})', lambda m: chr(int(m.group(1), 8)), fld[4])
                if (path == mp or path.startswith(mp.rstrip('/') + '/')) and len(mp) >= best:
                    best, mro = len(mp), 'ro' in fld[5].split(',')
    except (OSError, ValueError, IndexError): pass
    return ro or bool(mro)

def _run(root, product):
    root, product = os.path.abspath(root), os.path.abspath(product)
    if (os.path.islink(root) or os.path.islink(product) or not os.path.isdir(root) or not os.path.isdir(product)
            or os.path.realpath(root) == os.path.realpath(product) or os.path.samefile(root, product)):
        raise ValueError('ROOT and PRODUCT must be distinct non-symlink directories')
    if not _readonly(root) or _readonly(product): raise ValueError('ROOT must be read-only and PRODUCT writable')
    apex = os.path.join(root, 'system', 'apex')
    if not stat.S_ISDIR(os.lstat(apex).st_mode): raise ValueError('system/apex must be a directory')
    if any(not stat.S_ISDIR(os.lstat(os.path.join(apex, n)).st_mode) for n in APEXES): raise ValueError('required expanded APEX directories are missing')
    for dp, dns, fns in os.walk(apex):
        if any(n.endswith(('.apex', '.capex')) for n in dns + fns): raise ValueError('packed .apex/.capex entries are not allowed')
    bp = os.path.join(product, 'build.prop')
    if not stat.S_ISREG(os.lstat(bp).st_mode): raise ValueError('PRODUCT/build.prop must be an existing regular file')
    fd = os.open(bp, os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(fd, 'r+b') as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode): raise ValueError('PRODUCT/build.prop is not a regular file')
        old = f.read().decode('utf-8', 'surrogateescape')
        new = configure(old)
        if new != old:
            f.seek(0)
            f.write(new.encode('utf-8', 'surrogateescape'))
            f.truncate()

def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2: raise SystemExit('usage: python3 apex_config.py ROOT PRODUCT')
    _run(argv[0], argv[1])

if __name__ == '__main__':
    try: main()
    except (OSError, ValueError) as e: raise SystemExit(f'error: {e}')
