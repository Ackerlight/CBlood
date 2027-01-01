"""Read the user portion of Clang's JSON dump and resolve header references lazily."""
import json
import mmap
import os
import re
import subprocess
import tempfile


def walk(node):
    yield node
    for child in node.get('inner', ()):
        yield from walk(child)


class Dump:
    # A single libc++ include can produce hundreds of MB. Keep the dump on
    # disk and decode only the relevant subtrees of Clang's pretty JSON.
    def __init__(self, command):
        with tempfile.TemporaryFile() as out:
            subprocess.run(command, stdout=out, check=True)
            if os.name == 'nt':
                # Clang's pretty-printed JSON may use CRLF. Normalize on disk
                # so header-heavy ASTs still need only one line in memory.
                out.seek(0)
                with tempfile.TemporaryFile() as normalized:
                    normalized.writelines(line.replace(b'\r\n', b'\n') for line in out)
                    normalized.flush()
                    self.data = mmap.mmap(normalized.fileno(), 0, access=mmap.ACCESS_READ)
            else:
                self.data = mmap.mmap(out.fileno(), 0, access=mmap.ACCESS_READ)

    def roots(self):
        start = 0
        while True:
            start = self.data.find(b'\n    {\n      "id":', start)
            if start < 0:
                break
            end = self.data.find(b'\n    }', start) + 6
            if end < start:
                raise ValueError('malformed Clang AST')
            prefix = self.data[start:min(end, start + 4096)].split(b'\n      "inner":', 1)[0]
            alias = b'"kind": "TypedefDecl"' in prefix or b'"kind": "TypeAliasDecl"' in prefix or b'"kind": "EnumDecl"' in prefix
            if (alias or b'"includedFrom":' not in prefix) and b'"isImplicit": true' not in prefix:
                yield json.loads(self.data[start:end])
            start = end

    def lookup(self, ident):
        needle = b'"id": "' + ident.encode('ascii') + b'",'
        pos = 0
        while True:
            pos = self.data.find(needle, pos)
            if pos < 0:
                return None
            start = self.data.rfind(b'{', 0, pos)
            pos += len(needle)
            if not re.match(rb'\s*"kind": "\w+",\s*"loc":', self.data[pos:pos+256]):
                continue
            indent = start - self.data.rfind(b'\n', 0, start) - 1
            end = self.data.find(b'\n' + b' ' * indent + b'}', pos)
            if end >= 0:
                return json.loads(self.data[start:end + indent + 2])
