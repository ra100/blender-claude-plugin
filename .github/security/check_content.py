"""Check tracked text files for hidden characters and extract Python snippets.

Usage: python check_content.py <snippet-output-dir>

Agents read the raw text of the skill files, so characters that reviewers cannot
see (zero-width, bidi overrides, Unicode tags) could carry hidden instructions.
Python code blocks are written out as .py files so that Bandit can scan them.
They are padded with blank lines, so reported line numbers match the Markdown.
"""

import ast
import pathlib
import re
import subprocess
import sys
import textwrap
import unicodedata

FENCE = re.compile(
    r"^[ \t]*(?P<fence>`{3,}|~{3,})[ \t]*(?:python3?|py)\b[^\n]*\n"
    r"(?P<code>.*?)^[ \t]*(?P=fence)",
    re.DOTALL | re.MULTILINE | re.IGNORECASE,
)


def is_hidden(char):
    if char in "\t\n\r":
        return False
    # Control, format (zero-width, bidi, tags), private use, unassigned, separators.
    if unicodedata.category(char) in {"Cc", "Cf", "Co", "Cn", "Zl", "Zp"}:
        return True
    # Variation selectors can encode arbitrary bytes. U+FE0F is normal in emoji.
    return 0xFE00 <= ord(char) <= 0xFE0E or 0xE0100 <= ord(char) <= 0xE01EF


def tracked_files():
    output = subprocess.run(
        ["git", "ls-files", "-z"], check=True, capture_output=True
    ).stdout
    return [pathlib.Path(name) for name in output.decode().split("\0") if name]


def main(out_dir):
    errors = []
    snippets = 0
    for path in tracked_files():
        data = path.read_bytes()
        if b"\0" in data:
            continue  # Binary file: covered by the ClamAV job.
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError as error:
            errors.append(f"{path}: not valid UTF-8 ({error})")
            continue

        for number, line in enumerate(text.split("\n"), start=1):
            for char in sorted(set(filter(is_hidden, line))):
                name = unicodedata.name(char, "unnamed")
                errors.append(f"{path}:{number}: hidden U+{ord(char):04X} ({name})")

        if path.suffix.lower() != ".md":
            continue
        for match in FENCE.finditer(text):
            first_line = text.count("\n", 0, match.start("code")) + 1
            code = textwrap.dedent(match["code"])
            try:
                ast.parse(code)
            except (SyntaxError, ValueError) as error:
                # Bandit skips files it cannot parse, so do not let them through.
                errors.append(f"{path}:{first_line}: cannot parse snippet ({error})")
                continue
            target = out_dir / path.parent / f"{path.name}.L{first_line}.py"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(("\n" * (first_line - 1) + code).encode())
            snippets += 1

    print(f"Extracted {snippets} Python snippets to {out_dir}")
    for error in errors:
        print(f"ERROR {ascii(error)[1:-1]}")
    return 1 if errors else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(pathlib.Path(sys.argv[1])))
