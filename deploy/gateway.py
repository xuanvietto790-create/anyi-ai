"""Replace only the known Anyi gateway fragment in the static H5 server."""
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
BEGIN = '    # BEGIN anyi-ai gateway\n'
END = '    # END anyi-ai gateway\n'


def render(source):
    new = (HERE / 'ai.conf').read_text()
    if not new.startswith(BEGIN) or not new.endswith(END):
        raise ValueError('Invalid gateway fragment')
    if BEGIN in source or END in source:
        if source.count(BEGIN) != 1 or source.count(END) != 1:
            raise ValueError('Ambiguous gateway markers')
        start = source.index(BEGIN)
        stop = source.index(END, start) + len(END)
        return source[:start] + new + source[stop:]

    # Match complete older releases, including the nested cache condition.
    # Other locations in the same file are owned by the web deployment.
    for filename in ('ai-legacy.conf', 'ai-v1.conf'):
        old = (HERE / filename).read_text()
        if source.count(old) == 1:
            return source.replace(old, new, 1)

    roots = list(re.finditer(r'(?m)^[ \t]*location\s+/\s*\{', source))
    if (len(roots) != 1 or 'root /usr/share/nginx/html;' not in source
            or re.search(r'(?m)^\s*location\s+(?:[=^~*]+\s+)?/(?:ai|game)\b|^\s*location\s+=\s+/\s*\{', source)
            or '$anyi_ai_backend' in source):
        raise ValueError('Unrecognized gateway configuration. No changes made.')
    pos = roots[0].start()
    return source[:pos] + new + source[pos:]


if __name__ == '__main__':
    (HERE / 'after').write_text(render((HERE / 'before').read_text()))
