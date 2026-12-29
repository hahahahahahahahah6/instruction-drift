"""Small, deliberately lexical instruction-claim extractors."""
from dataclasses import dataclass
import re

EXTENSIONS = tuple('.' + x for x in (
    'py js ts md json yaml yml toml sh go rs txt tsx jsx mjs cjs mts cts '
    'cpp cc cxx hpp h cs java rb php swift kt kts scala sql html css scss '
    'vue svelte mdx markdown cfg ini').split())
SPECIAL = {'dockerfile', 'makefile', 'gnumakefile', '.gitignore', '.dockerignore', 'license'}
ROOTS = ('src/', 'tests/', 'docs/', 'examples/', 'scripts/', 'bin/')
TOKEN = re.compile(r"[^\s`\"'<>|;()]+")
BACKTICK = re.compile(r'`([^`]+)`')
PROHIBITION = re.compile(
    r'\b(?:do not|don[\'’]t|never|must not)\s+(?:use|import)\s+`?([\w@][\w.\-@/]*)'
    r'|\bavoid\s+(?:(?:using|importing)\s+)?`?([\w@][\w.\-@/]*)', re.IGNORECASE)

@dataclass(frozen=True)
class Claim:
    line: int
    kind: str
    claim: str


def path_token(token):
    """Return a normalized path claim, or None for unsupported tokens."""
    token = token.lstrip(',:!?[]{}').rstrip('.,:!?[]{}')
    if '*' in token or '://' in token:
        return None
    token = token.replace('\\', '/')
    token = re.split(r'[#?]', token, maxsplit=1)[0]
    token = re.sub(r':\d+(?::\d+)?$', '', token)
    bare = token[2:] if token.startswith('./') else token
    if '/' in token and (bare.lower().endswith(EXTENSIONS) or bare.startswith(ROOTS)
                         or bare.rsplit('/', 1)[-1].lower() in SPECIAL):
        return token
    return None


def make_claims(command):
    """Extract literal make targets and their optional working directory."""
    words = re.split(r'\s+', re.split(r'&&|[;|>]', command, maxsplit=1)[0].strip())
    if not words or words[0] != 'make':
        return []
    directory = None
    targets = []
    i = 1
    while i < len(words):
        word = words[i]
        if word in ('-C', '--directory', '-f', '--file', '--makefile', '-j', '--jobs'):
            if i + 1 < len(words):
                if word in ('-C', '--directory'):
                    directory = words[i + 1]
                i += 2
                continue
            break
        if word.startswith('--directory='):
            directory = word.split('=', 1)[1]
        elif word.startswith('-C') and len(word) > 2:
            directory = word[2:]
        elif word.startswith('-') or '=' in word:
            pass
        else:
            targets.append(word)
        i += 1
    return [('make -C ' + directory + ' ' if directory else 'make ') + t for t in targets]


def extract(text):
    """Extract claims in line order; command paths have a single kind."""
    result = []
    for number, line in enumerate(text.splitlines(), 1):
        spans = list(BACKTICK.finditer(line))
        whole = {}
        for span in spans:
            value = span.group(1)
            if ' ' in value and not re.search(r'[;&|<>$()]', value):
                path = path_token(value)
                if path and not re.match(r'^(?:python\d*|make|node|sh|bash)\s', value):
                    whole[span.start(1)] = (span, path)
        for match in TOKEN.finditer(line):
            containing = next(((span, path) for span, path in whole.values()
                               if span.start(1) <= match.start() < span.end(1)), None)
            if containing:
                span, path = containing
                if match.start() == span.start(1):
                    result.append(Claim(number, 'referenced-file', path))
                continue
            path = path_token(match.group())
            if path:
                command = any(s.start(1) <= match.start() < s.end(1)
                              and (len(s.group(1).split()) > 1 or s.group(1).startswith('./'))
                              for s in spans)
                result.append(Claim(number, 'script-in-command' if command else
                                    'referenced-file', path))
        for span in spans:
            for claim in make_claims(span.group(1)):
                result.append(Claim(number, 'script-in-command', claim))
        for match in PROHIBITION.finditer(line):
            result.append(Claim(number, 'prohibition-contradiction',
                                (match.group(1) or match.group(2)).rstrip('.,:;!?')))
    return list(dict.fromkeys(result))
